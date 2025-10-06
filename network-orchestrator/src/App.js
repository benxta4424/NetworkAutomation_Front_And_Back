import React, { useState, useEffect } from 'react';
import { Check, Circle, Loader2, Play, Upload, Settings } from 'lucide-react';

export default function TestbedOrchestrator() {
  const [testbedFile, setTestbedFile] = useState(null);
  const [uploadedFilename, setUploadedFilename] = useState('');
  const [isDragging, setIsDragging] = useState(false);
  const [isOrchestrating, setIsOrchestrating] = useState(false);
  const [error, setError] = useState('');
  const [steps, setSteps] = useState([
    { id: 1, name: 'Load testbed', completed: false, inProgress: false },
    { id: 2, name: 'Server interfaces', completed: false, inProgress: false },
    { id: 3, name: 'Router Configuration', completed: false, inProgress: false },
    { id: 4, name: 'FTD Initial setup', completed: false, inProgress: false }
  ]);

  const [apiBaseUrl, setApiBaseUrl] = useState('');
  const [tempApiUrl, setTempApiUrl] = useState('');
  const [backendConnected, setBackendConnected] = useState(false);
  const [showSettings, setShowSettings] = useState(true);
  const [isCheckingConnection, setIsCheckingConnection] = useState(false);

  useEffect(() => {
    if (!apiBaseUrl) return;

    const checkBackend = async () => {
      setIsCheckingConnection(true);
      try {
        const response = await fetch(`${apiBaseUrl}/health`, {
          method: 'GET',
          headers: { 'Accept': 'application/json' },
        });
        
        if (response.ok) {
          setBackendConnected(true);
          setError('');
        } else {
          setBackendConnected(false);
          setError(`Backend returned status ${response.status}`);
        }
      } catch (err) {
        setBackendConnected(false);
        setError('Cannot connect to backend. Check your URL and make sure Flask is running.');
      } finally {
        setIsCheckingConnection(false);
      }
    };
    
    checkBackend();
  }, [apiBaseUrl]);

  useEffect(() => {
    if (!isOrchestrating || !apiBaseUrl) return;

    const pollInterval = setInterval(async () => {
      try {
        const response = await fetch(`${apiBaseUrl}/status`);
        if (!response.ok) throw new Error('Failed to fetch status');

        const data = await response.json();

        setSteps(prevSteps =>
          prevSteps.map(step => {
            const backendStep = data.steps.find(s => s.id === step.id);
            return backendStep ? {
              ...step,
              completed: backendStep.completed || false,
              inProgress: backendStep.inProgress || false
            } : step;
          })
        );

        const allComplete = data.steps.every(step => step.completed);
        if (allComplete) {
          setIsOrchestrating(false);
        }
      } catch (err) {
        console.error('Failed to fetch status:', err);
      }
    }, 2000);

    return () => clearInterval(pollInterval);
  }, [isOrchestrating, apiBaseUrl]);

  const handleSaveApiUrl = () => {
    let url = tempApiUrl.trim();
    if (url.endsWith('/')) url = url.slice(0, -1);
    if (!url.endsWith('/api')) url = url + '/api';
    setApiBaseUrl(url);
    setShowSettings(false);
  };

  const processFile = async (file) => {
    if (!file.name.endsWith('.yaml') && !file.name.endsWith('.yml')) {
      setError('Please upload a YAML file (.yaml or .yml)');
      return;
    }

    if (!apiBaseUrl) {
      setError('Please configure backend URL first');
      setShowSettings(true);
      return;
    }

    setError('');
    setTestbedFile(file);

    const formData = new FormData();
    formData.append('file', file);

    try {
      const response = await fetch(`${apiBaseUrl}/upload`, {
        method: 'POST',
        body: formData,
      });

      if (!response.ok) {
        const data = await response.json();
        throw new Error(data.error || 'Upload failed');
      }

      const data = await response.json();
      setUploadedFilename(data.filename);
      setSteps(steps.map(step => ({ ...step, completed: false, inProgress: false })));
    } catch (err) {
      setError(err.message);
      setTestbedFile(null);
    }
  };

  const handleFileUpload = async (e) => {
    const file = e.target.files[0];
    if (file) await processFile(file);
  };

  const handleDragOver = (e) => {
    e.preventDefault();
    e.stopPropagation();
    if (!isOrchestrating) setIsDragging(true);
  };

  const handleDragLeave = (e) => {
    e.preventDefault();
    e.stopPropagation();
    setIsDragging(false);
  };

  const handleDrop = async (e) => {
    e.preventDefault();
    e.stopPropagation();
    setIsDragging(false);
    if (isOrchestrating) return;
    const file = e.dataTransfer.files[0];
    if (file) await processFile(file);
  };

  const handleOrchestrate = async () => {
    if (!uploadedFilename) {
      setError('Please upload a testbed YAML file first');
      return;
    }

    if (!apiBaseUrl) {
      setError('Please configure backend URL first');
      setShowSettings(true);
      return;
    }

    setError('');
    setIsOrchestrating(true);

    try {
      const response = await fetch(`${apiBaseUrl}/orchestrate`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ testbed_file: uploadedFilename }),
      });

      if (!response.ok) {
        const data = await response.json();
        throw new Error(data.error || 'Orchestration failed to start');
      }
    } catch (err) {
      setError(err.message);
      setIsOrchestrating(false);
    }
  };

  return (
    <div style={{
      minHeight: '100vh',
      background: 'linear-gradient(135deg, #667eea 0%, #764ba2 100%)',
      padding: '40px 20px',
      fontFamily: '-apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif'
    }}>
      <div style={{
        maxWidth: '600px',
        margin: '0 auto',
        background: 'white',
        borderRadius: '12px',
        boxShadow: '0 20px 60px rgba(0,0,0,0.3)',
        padding: '40px',
      }}>
        <h1 style={{
          fontSize: '28px',
          fontWeight: '700',
          marginBottom: '10px',
          color: '#1a202c',
          textAlign: 'center'
        }}>
          Testbed Orchestration
        </h1>

        <div style={{ textAlign: 'center', marginBottom: '20px' }}>
          <button
            onClick={() => setShowSettings(!showSettings)}
            style={{
              background: 'transparent',
              border: 'none',
              color: '#667eea',
              cursor: 'pointer',
              fontSize: '14px',
              textDecoration: 'underline',
              display: 'flex',
              alignItems: 'center',
              gap: '6px',
              margin: '0 auto'
            }}
          >
            <Settings size={16} />
            {showSettings ? 'Hide Settings' : 'Configure Backend'}
          </button>
        </div>

        {showSettings && (
          <div style={{
            background: '#f7fafc',
            padding: '20px',
            borderRadius: '8px',
            marginBottom: '20px',
            border: '2px solid #e2e8f0'
          }}>
            <label style={{
              display: 'block',
              fontSize: '14px',
              fontWeight: '600',
              marginBottom: '8px',
              color: '#4a5568'
            }}>
              Backend URL (ngrok or local)
            </label>
            <input
              type="text"
              value={tempApiUrl}
              onChange={(e) => setTempApiUrl(e.target.value)}
              placeholder="https://xxxx-xx-xx-xx-xx.ngrok-free.app"
              style={{
                width: '100%',
                padding: '10px',
                border: '2px solid #e2e8f0',
                borderRadius: '6px',
                fontSize: '14px',
                fontFamily: 'monospace',
                marginBottom: '12px'
              }}
            />
            <div style={{
              fontSize: '12px',
              color: '#718096',
              marginBottom: '12px',
              lineHeight: '1.5'
            }}>
              Examples:<br />
              • https://1234-56-78-90-12.ngrok-free.app<br />
              • http://localhost:5000<br />
              • http://192.168.1.100:5000
            </div>
            <button
              onClick={handleSaveApiUrl}
              disabled={!tempApiUrl.trim()}
              style={{
                width: '100%',
                padding: '10px',
                background: tempApiUrl.trim() ? '#667eea' : '#cbd5e0',
                color: 'white',
                border: 'none',
                borderRadius: '6px',
                fontSize: '14px',
                fontWeight: '600',
                cursor: tempApiUrl.trim() ? 'pointer' : 'not-allowed'
              }}
            >
              Save & Connect
            </button>
          </div>
        )}

        {apiBaseUrl && (
          <div style={{
            background: backendConnected ? '#d4edda' : '#fff3cd',
            color: backendConnected ? '#155724' : '#856404',
            padding: '12px 16px',
            borderRadius: '8px',
            marginBottom: '20px',
            fontSize: '14px',
            display: 'flex',
            alignItems: 'center',
            gap: '8px'
          }}>
            {isCheckingConnection ? (
              <>
                <Loader2 size={16} style={{ animation: 'spin 1s linear infinite' }} />
                Checking connection...
              </>
            ) : backendConnected ? (
              <>
                <Check size={16} />
                Connected to: {apiBaseUrl}
              </>
            ) : (
              <>⚠️ Not connected: {apiBaseUrl}</>
            )}
          </div>
        )}

        {error && (
          <div style={{
            background: '#fed7d7',
            color: '#c53030',
            padding: '12px 16px',
            borderRadius: '8px',
            marginBottom: '20px',
            fontSize: '14px'
          }}>
            {error}
          </div>
        )}

        <div style={{ marginBottom: '30px' }}>
          <label style={{
            display: 'block',
            fontSize: '14px',
            fontWeight: '600',
            marginBottom: '8px',
            color: '#4a5568'
          }}>
            Upload Testbed YAML
          </label>
          <div
            style={{
              border: isDragging ? '2px dashed #667eea' : '2px dashed #e2e8f0',
              borderRadius: '8px',
              padding: '24px',
              textAlign: 'center',
              background: testbedFile ? '#f0fff4' : isDragging ? '#eef2ff' : '#f7fafc',
              transition: 'all 0.3s'
            }}
            onDragOver={handleDragOver}
            onDragLeave={handleDragLeave}
            onDrop={handleDrop}
          >
            <input
              type="file"
              accept=".yaml,.yml"
              onChange={handleFileUpload}
              disabled={isOrchestrating || !backendConnected}
              style={{ display: 'none' }}
              id="file-upload"
            />
            <label
              htmlFor="file-upload"
              style={{
                cursor: (isOrchestrating || !backendConnected) ? 'not-allowed' : 'pointer',
                display: 'inline-block'
              }}
            >
              <div style={{
                padding: '12px 24px',
                background: (isOrchestrating || !backendConnected) ? '#cbd5e0' : '#667eea',
                color: 'white',
                borderRadius: '8px',
                fontSize: '16px',
                fontWeight: '600',
                display: 'inline-block',
                marginBottom: '8px'
              }}>
                <Upload size={16} style={{ display: 'inline', marginRight: '8px', verticalAlign: 'middle' }} />
                Choose YAML File
              </div>
              <div style={{
                fontSize: '14px',
                color: '#718096',
                marginTop: '8px'
              }}>
                or drag and drop here
              </div>
            </label>
            {testbedFile && (
              <div style={{
                marginTop: '16px',
                fontSize: '14px',
                color: '#2d3748'
              }}>
                <div style={{ fontWeight: '600', marginBottom: '4px' }}>
                  ✓ File uploaded: {testbedFile.name}
                </div>
                <div style={{ color: '#718096', fontSize: '12px' }}>
                  {(testbedFile.size / 1024).toFixed(2)} KB
                </div>
              </div>
            )}
          </div>
        </div>

        <div style={{
          background: '#f7fafc',
          borderRadius: '8px',
          padding: '24px',
          marginBottom: '30px'
        }}>
          <h2 style={{
            fontSize: '18px',
            fontWeight: '600',
            marginBottom: '20px',
            color: '#2d3748'
          }}>
            Orchestration Steps
          </h2>

          {steps.map((step) => (
            <div key={step.id} style={{ marginBottom: '16px' }}>
              <div style={{
                display: 'flex',
                alignItems: 'center',
                gap: '12px'
              }}>
                <div style={{
                  width: '32px',
                  height: '32px',
                  display: 'flex',
                  alignItems: 'center',
                  justifyContent: 'center',
                  borderRadius: '50%',
                  background: step.completed ? '#48bb78' : step.inProgress ? '#667eea' : '#e2e8f0',
                  transition: 'all 0.3s'
                }}>
                  {step.completed ? (
                    <Check size={20} color="white" />
                  ) : step.inProgress ? (
                    <Loader2 size={20} color="white" style={{ animation: 'spin 1s linear infinite' }} />
                  ) : (
                    <Circle size={20} color="#a0aec0" />
                  )}
                </div>
                <span style={{
                  fontSize: '16px',
                  color: step.completed || step.inProgress ? '#1a202c' : '#718096',
                  fontWeight: step.inProgress ? '600' : '400',
                  transition: 'all 0.3s'
                }}>
                  {step.name}
                </span>
              </div>
            </div>
          ))}
        </div>

        <button
          onClick={handleOrchestrate}
          disabled={!testbedFile || isOrchestrating || !backendConnected}
          style={{
            width: '100%',
            padding: '16px',
            background: (!testbedFile || isOrchestrating || !backendConnected) ? '#cbd5e0' : '#667eea',
            color: 'white',
            border: 'none',
            borderRadius: '8px',
            fontSize: '18px',
            fontWeight: '700',
            cursor: (!testbedFile || isOrchestrating || !backendConnected) ? 'not-allowed' : 'pointer',
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'center',
            gap: '10px',
            transition: 'background 0.2s'
          }}
        >
          <Play size={20} />
          {isOrchestrating ? 'Orchestrating...' : 'Start Orchestration'}
        </button>

        <style>{`
          @keyframes spin {
            from { transform: rotate(0deg); }
            to { transform: rotate(360deg); }
          }
        `}</style>
      </div>
    </div>
  );
}