import asyncio
import os
import threading
from flask import Flask, request, jsonify, send_from_directory
from flask_cors import CORS
from werkzeug.utils import secure_filename
from orchestrator import NetworkOrchestrator

# Serve React build from static folder
app = Flask(__name__, static_folder='static', static_url_path='')
CORS(app)

UPLOAD_FOLDER = 'uploads'
ALLOWED_EXTENSIONS = {'yaml', 'yml'}

if not os.path.exists(UPLOAD_FOLDER):
    os.makedirs(UPLOAD_FOLDER)

app.config['UPLOAD_FOLDER'] = UPLOAD_FOLDER

# Store orchestrator instance
current_orchestrator = None
orchestration_status = {
    'step': 0,
    'steps': [
        {'id': 1, 'name': 'Load testbed', 'completed': False, 'inProgress': False},
        {'id': 2, 'name': 'Server interfaces', 'completed': False, 'inProgress': False},
        {'id': 3, 'name': 'Router Configuration', 'completed': False, 'inProgress': False},
        {'id': 4, 'name': 'FTD Initial setup', 'completed': False, 'inProgress': False}
    ]
}

# Lock for thread-safe status updates
status_lock = threading.Lock()


def allowed_file(filename):
    return '.' in filename and filename.rsplit('.', 1)[1].lower() in ALLOWED_EXTENSIONS


def update_step_status(step_id, completed=False, in_progress=False):
    """Update the status of a specific step (thread-safe)"""
    with status_lock:
        # Update the specific step
        for step in orchestration_status['steps']:
            if step['id'] == step_id:
                step['completed'] = completed
                step['inProgress'] = in_progress
                break

        # Update current step
        orchestration_status['step'] = step_id


def reset_all_steps():
    """Reset all steps to initial state"""
    with status_lock:
        for step in orchestration_status['steps']:
            step['completed'] = False
            step['inProgress'] = False
        orchestration_status['step'] = 0


@app.route('/api/upload', methods=['POST'])
def upload_testbed():
    """Upload and store the testbed YAML file"""
    if 'file' not in request.files:
        return jsonify({'error': 'No file provided'}), 400

    file = request.files['file']

    if file.filename == '':
        return jsonify({'error': 'No file selected'}), 400

    if not allowed_file(file.filename):
        return jsonify({'error': 'Invalid file type. Only YAML files are allowed'}), 400

    filename = secure_filename(file.filename)
    filepath = os.path.join(app.config['UPLOAD_FOLDER'], filename)
    file.save(filepath)

    # Reset orchestration status
    reset_all_steps()

    return jsonify({
        'message': 'File uploaded successfully',
        'filename': filename,
        'filepath': filepath
    }), 200


@app.route('/api/orchestrate', methods=['POST'])
def start_orchestration():
    """Start the orchestration process"""
    global current_orchestrator

    data = request.json
    testbed_file = data.get('testbed_file')

    if not testbed_file:
        return jsonify({'error': 'No testbed file specified'}), 400

    filepath = os.path.join(app.config['UPLOAD_FOLDER'], testbed_file)

    if not os.path.exists(filepath):
        return jsonify({'error': 'Testbed file not found'}), 404

    try:
        # Reset status before starting
        reset_all_steps()

        # Initialize orchestrator with the uploaded file
        current_orchestrator = NetworkOrchestrator(test_bed=filepath)

        # Start orchestration in background thread
        thread = threading.Thread(target=run_orchestration_sync)
        thread.daemon = True
        thread.start()

        return jsonify({
            'message': 'Orchestration started',
            'status': orchestration_status
        }), 200

    except Exception as e:
        return jsonify({'error': str(e)}), 500


def run_orchestration_sync():
    """Wrapper to run async orchestration in a thread with new event loop"""
    # Create a new event loop for this thread
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)

    try:
        loop.run_until_complete(run_orchestration())
    finally:
        loop.close()


async def run_orchestration():
    """Run the full orchestration process"""
    global current_orchestrator

    try:
        # Step 1: Load testbed
        print("Step 1: Loading testbed...")
        update_step_status(1, in_progress=True)
        if current_orchestrator.load_testbed():
            update_step_status(1, completed=True)
        else:
            print("Failed to load testbed")
            return

        # Step 2: Configure server interfaces
        print("Step 2: Configuring server interfaces...")
        update_step_status(2, in_progress=True)
        if current_orchestrator.server_interfaces():
            update_step_status(2, completed=True)
        else:
            print("Failed to configure server interfaces")
            return

        # Add server routes (part of step 2)
        print("Step 2: Adding server routes...")
        if not current_orchestrator.add_server_routes():
            print("Failed to add server routes")
            return

        # Step 3: Configure routers
        print("Step 3: Configuring routers...")
        update_step_status(3, in_progress=True)
        if await current_orchestrator.configure_first_three_routers():
            update_step_status(3, completed=True)
        else:
            print("Failed to configure routers")
            return

        # Step 4: Configure FTD
        print("Step 4: Configuring FTD initial setup...")
        update_step_status(4, in_progress=True)
        if await current_orchestrator.full_ftd_config():
            update_step_status(4, completed=True)
        else:
            print("Failed to configure FTD")
            return

        print("Orchestration complete!")

    except Exception as e:
        print(f"Orchestration error: {e}")
        import traceback
        traceback.print_exc()


@app.route('/api/status', methods=['GET'])
def get_status():
    """Get current orchestration status"""
    with status_lock:
        return jsonify(orchestration_status), 200


@app.route('/api/health', methods=['GET'])
def health_check():
    """Health check endpoint"""
    return jsonify({'status': 'healthy'}), 200


@app.route('/')
def serve_react():
    """Serve React app"""
    return send_from_directory(app.static_folder, 'index.html')


@app.route('/<path:path>')
def serve_static(path):
    """Serve static files"""
    if os.path.exists(os.path.join(app.static_folder, path)):
        return send_from_directory(app.static_folder, path)
    else:
        return send_from_directory(app.static_folder, 'index.html')


if __name__ == '__main__':
    # Suppress SSL warnings for development
    import urllib3

    urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

    app.run(debug=True, port=5000, threaded=True)