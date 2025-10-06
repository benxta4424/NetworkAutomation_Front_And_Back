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
            print(f"Testbed loaded successfully from {self.test_bed_path}")
            print(f"Devices found: {list(self.test_bed.devices.keys())}")
            return True
        except Exception as e:
            print(e)
            return False

    def server_interfaces(self):
        try:
            server = self.test_bed.devices["UbuntuServer"]
            print(f"Configuring server interfaces for {server.name}...")

            for interface_name, interface in server.interfaces.items():

                result = subprocess.run(
                    ["sudo", "ip", "address", "add", f"{interface.ipv4.compressed}", "dev", interface_name],
                    capture_output=True,
                    text=True
                )
                if result.returncode != 0 and "File exists" not in result.stderr:
                    return False

                result = subprocess.run(
                    ["sudo", "ip", "link", "set", interface_name, "up"],
                    capture_output=True,
                    text=True
                )
                if result.returncode != 0:
                    return False


            return True
        except Exception as e:
            print(e)
            return False

    def add_server_routes(self):
        for network, gateway in self.server_routes.items():
            print(f"  Adding route {network} via {gateway}")
            result = subprocess.run(
                ["sudo", "ip", "route", "add", network, "via", gateway],
                capture_output=True,
                text=True
            )
            if result.returncode != 0 and "File exists" not in result.stderr:
                print(f" Failed to add route {network}: {result.stderr}")
                return False

        print(f"✓ Server routes added successfully")
        return True

    async def configure_single_router(self, device_name: str):
        try:
            print(f"  Starting configuration for {device_name}...")
            device = self.test_bed.devices[device_name]
            all_interface_commands = []
            rip_networks = set()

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

            dev_cmds = [
                cmds.format(
                    hostname=device_name,
                    domain="example.com",
                    username=device.credentials.default.username,
                    password=device.credentials.default.password.plaintext,
                )
                for cmds in device_commands
            ]

            all_rip_commands = [
                "router rip",
                "version 2",
                "no auto-summary",
            ]

            for rip_network in sorted(rip_networks):
                all_rip_commands.append(f"network {rip_network}")

            combine_all_commands = all_interface_commands + dev_cmds + all_rip_commands

            host = device.connections.telnet.ip.compressed
            port = device.connections.telnet.port
            conn = TelnetConnection(host, port)

            print(f"    Connecting to {device_name} at {host}:{port}...")
            await conn.connect()
            await conn.writeln("\n")
            await asyncio.sleep(2)

            print(f"    Sending configuration commands to {device_name}...")
            await conn.execute_commands(combine_all_commands)
            await conn.close()

            with self.lock:
                self.configured_passed.add(device_name)
            return True

        except Exception as e:
            print(e)
            import traceback
            traceback.print_exc()
            with self.lock:
                self.configured_failed.add(device_name)
            return False

    async def configure_first_three_routers(self):
        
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

            print(f"Router configuration completed: {success_count} successful, {failed_count} failed")

            return success_count == len(router_names)

        except Exception as e:
            print(e)
            return False

    async def configure_ftd_initial_setup(self):
        try:
            ftd_Dev = None
            for dev_name, dev_object in self.test_bed.devices.items():
                if dev_object.type == "ftd":
                    ftd_Dev = dev_object
                    break

            if not ftd_Dev:
                return False

            mgmt_interface = None
            for intf_name, intf_object in ftd_Dev.interfaces.items():
                if intf_object.alias == "initial":
                    mgmt_interface = intf_object
                    break

            if not mgmt_interface:
                return False

            print(f"Starting FTD initial setup for {ftd_Dev.name}...")

            host = ftd_Dev.connections.telnet.ip.compressed
            port = ftd_Dev.connections.telnet.port
            conn = TelnetConnection(host, port)

            print(f"Connecting to FTD at {host}:{port}...")
            await conn.connect()


            await asyncio.sleep(3)
            await conn.writeln("")
            await asyncio.sleep(3)

            output = await conn.readuntil(timeout=10)
            print(f"Initial FTD output received ({len(output)} chars)")

          
            if "firepower login:" in output.lower():
                print("Logging into FTD...")
                await conn.writeln(ftd_Dev.credentials.default.username)
                await asyncio.sleep(2)
                await conn.writeln("Admin123")
                await asyncio.sleep(4)
                output = await conn.readuntil(timeout=10)

            
            if "eula" in output.lower() or "press <enter>" in output.lower():
                print("Processing EULA...")
                await conn.writeln("")
                await asyncio.sleep(2)

                for page in range(25):
                    output = await conn.readuntil(timeout=5)
                    
                    if "--more--" in output.lower():
                        print(f"  EULA page {page + 1}...")
                        await conn.write(" ")
                        await asyncio.sleep(1)
                    elif "press <enter> to agree" in output.lower() or "'yes'" in output.lower():
                        print("Accepting EULA...")
                        await conn.writeln("")
                        await asyncio.sleep(3)
                        break

            get_password = ftd_Dev.credentials.default.password.plaintext

            await asyncio.sleep(2)
            output = await conn.readuntil(timeout=10)

            if "enter new password" in output.lower():
                print("Setting new password...")
                await conn.writeln(get_password)
                await asyncio.sleep(3)

                output = await conn.readuntil(timeout=10)

                if "confirm new password" in output.lower():
                    print("Confirming password...")
                    await conn.writeln(get_password)
                    await asyncio.sleep(5)

            # Network configuration prompts
            network_prompts = [
                ("ipv4", ""),
                ("ipv6", ""),
                ("dhcp", ""),
                ("management interface", mgmt_interface.ipv4.ip.compressed),
                ("netmask", mgmt_interface.ipv4.netmask.exploded),
                ("default gateway", str(list(mgmt_interface.ipv4.network.hosts())[0])),
                ("dns", ""),
                ("search domain", ""),
                ("locally", ""),
            ]

            for prompt_keyword, response in network_prompts:
                await asyncio.sleep(2)
                output = await conn.readuntil(timeout=10)
                
                if prompt_keyword in output.lower():
                    response_text = response if response else "<ENTER>"
                    print(f"  Prompt contains '{prompt_keyword}' -> Responding: {response_text}")
                    await conn.writeln(response)
                    await asyncio.sleep(2)

            await asyncio.sleep(5)
            await conn.close()

            return True

        except Exception as e:
            print(e)
            import traceback
            traceback.print_exc()
            return False

    def wait_for_fdm(self, ip, port=443, timeout=600):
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
                    return True
            except Exception:
                pass

            elapsed = int(time.time() - start_time)
            if elapsed % 30 == 0:
                print(f"  Still waiting... {elapsed}/{timeout}s elapsed")
            time.sleep(10)

        print(f"✗ FDM didn't start within {timeout}s")
        return False

    async def configure_fdm_via_api(self):
        # config initial
        try:
            ftd_device = None
            device_name = None

            for dev_name, dev_object in self.test_bed.devices.items():
                if dev_object.type == "ftd":
                    ftd_device = dev_object
                    device_name = dev_name
                    break

            if not ftd_device:
                return False

            mgmt_ip = None
            for intf_name, intf_object in ftd_device.interfaces.items():
                if intf_object.link.name == "management":
                    mgmt_ip = intf_object.ipv4.ip.compressed
                    break

            if not mgmt_ip:
                return False

            if not self.wait_for_fdm(mgmt_ip):
                return False

            print("Connecting to FDM API...")
            connector = SwaggerConnector(ftd_device)
            connector.connect()

            connector.accept_eula()
            print("EULA accepted via API")

            get_client = connector.get_swagger_client()
            get_interfaces = get_client.PhysicalInterfaces.getAllPhysicalInterface().result()

            print("Configuring physical interfaces...")
            for intf_name, intf_object in ftd_device.interfaces.items():
                if intf_object.link.name == "management":
                    continue

                for physical_interface in get_interfaces:
                    if intf_name in physical_interface.hardwareName:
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

                        print(f" {intf_name} configured successfully")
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

                except Exception as e:
                    print(e)

            with self.lock:
                self.configured_passed.add(device_name)

            print(f"✓ {device_name} fully configured via API")
            return True

        except Exception as e:
            print(e)
            import traceback
            traceback.print_exc()
            return False

    async def full_ftd_config(self):
        # config complet ftd
        print("\n Starting FTD Configuration ")

        if not await self.configure_ftd_initial_setup():
            print("✗ FTD initial setup failed")
            return False

        print("\nFTD CLI Setup Complete")
        print("=== Starting FTD API Configuration ===")

        if not await self.configure_fdm_via_api():
            print("configuration failed")
            return False

        print("\n=== configuration complete ===")
        return True