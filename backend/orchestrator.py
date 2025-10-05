import asyncio
import subprocess
import threading
import time

import requests
from pyats import topology

from scripts.backend.swagger_con import SwaggerConnector
from scripts.backend.telnet_con import TelnetConnection
from commands import device_commands, interface_commands


class NetworkOrchestrator:
    def __init__(self, test_bed="copie_testbed1.yaml"):
        self.test_bed_path = test_bed
        self.test_bed = None
        self.configured_passed = set()
        self.configured_failed = set()
        self.max_workers = 4
        self.lock = threading.Lock()

        self.server_routes = {
            "192.168.10.0/24": "192.168.200.1",
            "192.168.20.0/24": "192.168.200.1",
            "192.168.30.0/24": "192.168.200.2",
            "192.168.40.0/24": "192.168.200.3",
            "192.168.50.0/24": "192.168.200.4",
        }

    def load_testbed(self):
        """Load the testbed YAML file"""
        try:
            self.test_bed = topology.loader.load(self.test_bed_path)
            print(f"✓ Testbed loaded successfully from {self.test_bed_path}")
            print(f"  Devices found: {list(self.test_bed.devices.keys())}")
            return True
        except Exception as e:
            print(f"✗ Testbed load error: {e}")
            return False

    def server_interfaces(self):
        """Configure server network interfaces"""
        try:
            server = self.test_bed.devices["UbuntuServer"]
            print(f"Configuring server interfaces for {server.name}...")

            for interface_name, interface in server.interfaces.items():
                print(f"  Configuring {interface_name} with IP {interface.ipv4.compressed}")

                # Add IP address to interface
                result = subprocess.run(
                    ["sudo", "ip", "address", "add", f"{interface.ipv4.compressed}", "dev", interface_name],
                    capture_output=True,
                    text=True
                )
                if result.returncode != 0 and "File exists" not in result.stderr:
                    print(f"  ✗ Failed to add IP to {interface_name}: {result.stderr}")
                    return False

                # Bring interface up
                result = subprocess.run(
                    ["sudo", "ip", "link", "set", interface_name, "up"],
                    capture_output=True,
                    text=True
                )
                if result.returncode != 0:
                    print(f"  ✗ Failed to bring up {interface_name}: {result.stderr}")
                    return False

            print(f"✓ Server interfaces configured successfully")
            return True
        except Exception as e:
            print(f"✗ Server interface configuration error: {e}")
            return False

    def add_server_routes(self):
        """Add static routes to the server"""
        print("Adding server routes...")

        for network, gateway in self.server_routes.items():
            print(f"  Adding route {network} via {gateway}")
            result = subprocess.run(
                ["sudo", "ip", "route", "add", network, "via", gateway],
                capture_output=True,
                text=True
            )
            if result.returncode != 0 and "File exists" not in result.stderr:
                print(f"  ✗ Failed to add route {network}: {result.stderr}")
                return False

        print(f"✓ Server routes added successfully")
        return True

    async def configure_single_router(self, device_name: str):
        """Configure a single router"""
        try:
            print(f"  Starting configuration for {device_name}...")
            device = self.test_bed.devices[device_name]
            all_interface_commands = []
            rip_networks = set()

            # Generate interface commands
            for interface_name, interface_object in device.interfaces.items():
                if interface_object.link.name == "management" or interface_object.alias == "initial":
                    continue

                print(f"    Configuring interface {interface_name} with IP {interface_object.ipv4.compressed}")
                all_interface_commands.extend([
                    cmds.format(
                        interface=interface_name,
                        ip=interface_object.ipv4.ip.compressed,
                        sm=interface_object.ipv4.netmask.exploded
                    )
                    for cmds in interface_commands
                ])
                rip_networks.add(str(interface_object.ipv4.network.network_address))

            # Generate device commands
            dev_cmds = [
                cmds.format(
                    hostname=device_name,
                    domain="example.com",
                    username=device.credentials.default.username,
                    password=device.credentials.default.password.plaintext,
                )
                for cmds in device_commands
            ]

            # Generate RIP commands
            all_rip_commands = [
                "router rip",
                "version 2",
                "no auto-summary",
            ]

            for rip_network in sorted(rip_networks):
                all_rip_commands.append(f"network {rip_network}")

            # Combine all commands
            combine_all_commands = all_interface_commands + dev_cmds + all_rip_commands

            # Connect and configure
            host = device.connections.telnet.ip.compressed
            port = device.connections.telnet.port
            conn = TelnetConnection(host, port)

            print(f"    Connecting to {device_name} at {host}:{port}...")
            await conn.connect()
            await conn.writeln("\n")

            print(f"    Sending configuration commands to {device_name}...")
            await conn.execute_commands(combine_all_commands)
            await conn.close()

            with self.lock:
                self.configured_passed.add(device_name)
                print(f"  ✓ {device_name} configured successfully")
            return True

        except Exception as e:
            print(f"  ✗ {device_name} configuration failed: {e}")
            with self.lock:
                self.configured_failed.add(device_name)
            return False

    async def configure_first_three_routers(self):
        """Configure all routers in parallel"""
        try:
            router_names = [
                dev_name for dev_name, dev in self.test_bed.devices.items()
                if dev.type == "router"
            ]

            print(f"Configuring {len(router_names)} routers: {router_names}...")
            tasks = [self.configure_single_router(rtr_name) for rtr_name in router_names]
            results = await asyncio.gather(*tasks, return_exceptions=True)

            success_count = sum(1 for r in results if r is True)
            failed_count = len(router_names) - success_count

            print(f"✓ Router configuration completed: {success_count} successful, {failed_count} failed")

            return success_count == len(router_names)

        except Exception as e:
            print(f"✗ Router configuration failed: {e}")
            return False

    async def configure_ftd_initial_setup(self):
        """Complete FTD initial setup via CLI"""
        try:
            ftd_Dev = None
            for dev_name, dev_object in self.test_bed.devices.items():
                if dev_object.type == "ftd":
                    ftd_Dev = dev_object
                    break

            if not ftd_Dev:
                print("✗ FTD device not found")
                return False

            mgmt_interface = None
            for intf_name, intf_object in ftd_Dev.interfaces.items():
                if intf_object.alias == "initial":
                    mgmt_interface = intf_object
                    break

            if not mgmt_interface:
                print("✗ FTD management interface not found")
                return False

            print(f"Starting FTD initial setup for {ftd_Dev.name}...")

            host = ftd_Dev.connections.telnet.ip.compressed
            port = ftd_Dev.connections.telnet.port
            conn = TelnetConnection(host, port)

            print(f"Connecting to FTD at {host}:{port}...")
            await conn.connect()
            print("Connected to FTD")

            # Initial connection
            await asyncio.sleep(2)
            await conn.writeln("")
            await asyncio.sleep(2)

            # Read initial output
            output = await conn.readuntil(timeout=10)
            print(f"Initial FTD output received")

            # Handle login if needed
            if "firepower login:" in output:
                print("Logging into FTD...")
                await conn.writeln(ftd_Dev.credentials.default.username)
                await asyncio.sleep(2)
                await conn.writeln("Admin123")
                await asyncio.sleep(3)
                output = await conn.readuntil(timeout=10)

            # Handle EULA
            if "EULA" in output or "Press <ENTER>" in output:
                print("Processing EULA...")
                await conn.writeln("")

                # Handle --More-- prompts
                for page in range(20):  # Max 20 pages
                    await asyncio.sleep(2)
                    output = await conn.readuntil(timeout=5)

                    if "--More--" in output:
                        await conn.write(" ")  # Space to continue
                        print(f"  EULA page {page + 1}...")
                    elif "Please enter 'YES' or press <ENTER> to AGREE to the EULA:" in output:
                        print("Accepting EULA...")
                        await conn.writeln("")
                        await asyncio.sleep(3)
                        break
                    elif page == 19:
                        print("  EULA too long, continuing...")
                        break

            print("✓ EULA accepted")

            # Password setup
            get_password = ftd_Dev.credentials.default.password.plaintext

            # Wait for password prompt
            output = await conn.read_until_prompt("Enter new password:", timeout=10)

            if "Enter new password:" in output:
                print("Setting new password...")
                await conn.writeln(get_password)
                await asyncio.sleep(3)

                output = await conn.read_until_prompt("Confirm new password:", timeout=10)

                if "Confirm new password:" in output:
                    print("Confirming password...")
                    await conn.writeln(get_password)
                    await asyncio.sleep(5)

            # Network configuration prompts
            prompts = [
                ("IPv4?", ""),
                ("IPv6?", ""),
                ("Configure IPv4 via DHCP", ""),
                ("for the management interface", mgmt_interface.ipv4.ip.compressed),
                ("netmask for the management interface", mgmt_interface.ipv4.netmask.exploded),
                ("IPv4 default gateway", str(list(mgmt_interface.ipv4.network.hosts())[0])),
            ]

            for prompt_text, response in prompts:
                output = await conn.readuntil(timeout=10)
                print(f"  Prompt: {prompt_text}")

                if prompt_text.lower() in output.lower():
                    response_text = response if response else "<ENTER>"
                    print(f"  Responding with: {response_text}")
                    await conn.writeln(response if response else "")
                    await asyncio.sleep(2)

            # DNS and search domains
            output = await conn.readuntil(timeout=10)
            if 'DNS' in output or '208.67' in output:
                print("Skipping DNS configuration...")
                await conn.writeln('')
                await asyncio.sleep(5)

            output = await conn.readuntil(timeout=10)
            if 'search domains' in output.lower():
                print("Skipping search domains...")
                await conn.writeln('')
                await asyncio.sleep(5)

            output = await conn.readuntil(timeout=10)
            if 'locally' in output.lower():
                print("Selecting local management...")
                await conn.writeln('')
                await asyncio.sleep(5)

            await conn.close()

            print(f"✓ FTD initial setup completed successfully")
            return True

        except Exception as e:
            print(f"✗ FTD initial setup error: {e}")
            import traceback
            traceback.print_exc()
            return False

    def wait_for_fdm(self, ip, port=443, timeout=600):
        """Wait for FDM service to become available"""
        start_time = time.time()
        print(f"Waiting for FDM service at https://{ip}:{port}...")

        while time.time() < start_time + timeout:
            try:
                response = requests.get(
                    f"https://{ip}:{port}/api/versions",
                    verify=False,
                    timeout=5
                )

                if response.status_code in [200, 401]:
                    print("✓ FDM service is ready")
                    return True
            except Exception as e:
                pass

            elapsed = int(time.time() - start_time)
            if elapsed % 30 == 0:  # Print every 30 seconds
                print(f"  Still waiting... {elapsed}/{timeout}s elapsed")
            time.sleep(10)

        print(f"✗ FDM didn't start within {timeout}s")
        return False

    async def configure_fdm_via_api(self):
        """Configure FTD via FDM API"""
        try:
            ftd_device = None
            device_name = None

            for dev_name, dev_object in self.test_bed.devices.items():
                if dev_object.type == "ftd":
                    ftd_device = dev_object
                    device_name = dev_name
                    break

            if not ftd_device:
                print("✗ FTD device not found")
                return False

            mgmt_ip = None
            for intf_name, intf_object in ftd_device.interfaces.items():
                if intf_object.link.name == "management":
                    mgmt_ip = intf_object.ipv4.ip.compressed
                    break

            if not mgmt_ip:
                print("✗ Management IP not found")
                return False

            if not self.wait_for_fdm(mgmt_ip):
                return False

            print("Connecting to FDM API...")
            connector = SwaggerConnector(ftd_device)
            connector.connect()

            print("Accepting EULA via API...")
            connector.accept_eula()
            print("✓ EULA accepted via API")

            get_client = connector.get_swagger_client()
            get_interfaces = get_client.PhysicalInterfaces.getAllPhysicalInterface().result()

            print("Configuring physical interfaces...")
            for intf_name, intf_object in ftd_device.interfaces.items():
                if intf_object.link.name == "management":
                    continue

                for physical_interface in get_interfaces:
                    if intf_name in physical_interface.hardwareName:
                        print(f"  Configuring {intf_name} with IP {intf_object.ipv4.compressed}")
                        update_body = {
                            "id": physical_interface.id,
                            "type": physical_interface.type,
                            "version": physical_interface.version,
                            "name": physical_interface.name,
                            "hardwareName": physical_interface.hardwareName,
                            "mode": "ROUTED",
                            "enabled": True,
                            "ipv4": {
                                "ipType": "STATIC",
                                "ipAddress": {
                                    "ipAddress": intf_object.ipv4.ip.compressed,
                                    "netmask": str(intf_object.ipv4.netmask),
                                    "type": "ipv4address"
                                }
                            }
                        }

                        get_client.PhysicalInterfaces.editPhysicalInterface(
                            objId=physical_interface.id,
                            body=update_body,
                        ).result()

                        print(f"  ✓ {intf_name} configured successfully")
                        break

            print("Adding static routes...")
            routes_to_add = [
                ("192.168.10.0/24", "192.168.40.1"),
                ("192.168.20.0/24", "192.168.40.1"),
                ("192.168.30.0/24", "192.168.40.1"),
            ]

            for network, gateway in routes_to_add:
                try:
                    print(f"  Adding route {network} via {gateway}")
                    route_body = {
                        "type": "ipv4staticroute",
                        "networks": [{
                            "type": "network",
                            "value": network
                        }],
                        "gateway": {
                            "type": "ipv4address",
                            "ipAddress": gateway
                        },
                        "metric": 1
                    }

                    get_client.StaticRoutes.addStaticRoute(body=route_body).result()
                    print(f"  ✓ Route {network} via {gateway} added successfully")

                except Exception as e:
                    print(f"  ✗ Failed to add route {network}: {e}")

            with self.lock:
                self.configured_passed.add(device_name)

            print(f"✓ {device_name} fully configured via API")
            return True

        except Exception as e:
            print(f"✗ FDM API configuration error: {e}")
            import traceback
            traceback.print_exc()
            return False

    async def full_ftd_config(self):
        """Complete FTD configuration: CLI setup + API config"""
        print("\n=== Starting FTD Configuration ===")

        # Step 1: Initial CLI setup
        if not await self.configure_ftd_initial_setup():
            print("✗ FTD initial setup failed")
            return False

        print("\n✓ FTD CLI Setup Complete")
        print("=== Starting FTD API Configuration ===")

        # Step 2: API configuration
        if not await self.configure_fdm_via_api():
            print("✗ FTD API configuration failed")
            return False

        print("\n=== FTD Configuration Complete ===")
        return True


# Usage example
if __name__ == "__main__":
    orchestrator = NetworkOrchestrator()

    if not orchestrator.load_testbed():
        print("Failed to load testbed")
        exit(1)

    print("Starting full FTD configuration!")
    asyncio.run(orchestrator.full_ftd_config())