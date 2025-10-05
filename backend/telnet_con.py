import telnetlib3
import asyncio
import re


class TelnetConnection:
    def __init__(self, host, port):
        self.host = host
        self.port = port
        self.reader = None
        self.writer = None
        self.prompt_regex = re.compile(r'[#>]\s*$')

    async def connect(self):
        self.reader, self.writer = await telnetlib3.open_connection(
            self.host, self.port, encoding='utf-8', connect_minwait=0.5
        )

    async def write(self, data: str):
        """Write data without automatic newline"""
        self.writer.write(data)
        await self.writer.drain()
        await asyncio.sleep(0.5)  # Give device time to process

    async def writeln(self, data: str):
        """Write data with newline"""
        self.writer.write(data + '\n')
        await self.writer.drain()
        await asyncio.sleep(0.5)

    async def readuntil(self, timeout: float = 10.0):
        """Read until timeout, returning all accumulated data"""
        buffer = ''
        end_time = asyncio.get_event_loop().time() + timeout

        try:
            while asyncio.get_event_loop().time() < end_time:
                remaining = end_time - asyncio.get_event_loop().time()
                if remaining <= 0:
                    break

                try:
                    chunk = await asyncio.wait_for(
                        self.reader.read(8192),
                        timeout=min(remaining, 1.0)
                    )
                    if chunk:
                        buffer += chunk
                    else:
                        # No more data available
                        await asyncio.sleep(0.1)
                except asyncio.TimeoutError:
                    # No data in this interval, continue until full timeout
                    if buffer:  # If we have some data, return it
                        break
                    continue

        except Exception as e:
            print(f"Read error: {e}")

        return buffer

    async def read_until_prompt(self, prompt: str, timeout: float = 10.0):
        """Read until a specific prompt appears"""
        buffer = ''
        end_time = asyncio.get_event_loop().time() + timeout

        try:
            while asyncio.get_event_loop().time() < end_time:
                remaining = end_time - asyncio.get_event_loop().time()
                if remaining <= 0:
                    break

                try:
                    chunk = await asyncio.wait_for(
                        self.reader.read(8192),
                        timeout=min(remaining, 0.5)
                    )
                    if chunk:
                        buffer += chunk
                        if prompt in buffer:
                            return buffer
                except asyncio.TimeoutError:
                    if prompt in buffer:
                        return buffer
                    continue

        except Exception as e:
            print(f"Read error: {e}")

        return buffer

    async def execute_commands(self, commands: list):
        """Execute a list of commands, waiting for prompt after each"""
        for cmd in commands:
            await self.writeln(cmd)
            await asyncio.sleep(1)
            # Read response
            await self.readuntil(timeout=3)

    async def close(self):
        if self.writer:
            self.writer.close()
            if hasattr(self.writer, "wait_closed"):
                try:
                    await self.writer.wait_closed()
                except Exception:
                    pass