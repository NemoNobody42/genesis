"""Local terminal MCP service: a fixed set of read-only diagnostics, one tool each.

There is no shell and no tool takes arguments. The caller can only choose which
approved command to run. Settings come from the environment, and startup fails
if the token or the command list is missing or invalid.
"""
import asyncio
import os
import secrets

from mcp.server.fastmcp import FastMCP
from mcp.server.fastmcp.exceptions import ToolError
from mcp.server.transport_security import TransportSecuritySettings
from mcp.types import ToolAnnotations

# To add a command, edit this table and rebuild. Keep every argument literal.
COMMANDS = {
    'disk_usage': ('Show disk space for the filesystems this container can see.', ('/bin/df', '-hP')),
    'memory': ('Show memory totals from the kernel.', ('/bin/cat', '/proc/meminfo')),
    'load': ('Show load averages, then uptime in seconds.', ('/bin/cat', '/proc/loadavg', '/proc/uptime')),
    'kernel': ('Show the kernel name, release and architecture.', ('/bin/uname', '-srm')),
    'cpu_count': ('Show the number of available processors.', ('/usr/bin/nproc',)),
}
TIMEOUT = 8          # seconds; the Resonance connector gives up after 18
MAX_OUTPUT = 6000    # bytes; the Resonance connector truncates at 8000 characters
MAX_PARALLEL = 2
CHILD_ENV = {'PATH': '/usr/bin:/bin', 'LC_ALL': 'C'}  # never pass the token on


async def execute(argv, timeout=TIMEOUT, limit=MAX_OUTPUT):
    """Run a fixed argv without a shell and return its bounded output."""
    process = await asyncio.create_subprocess_exec(
        *argv, stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.STDOUT, env=CHILD_ENV, cwd='/')
    output, truncated = b'', False
    try:
        async with asyncio.timeout(timeout):
            while chunk := await process.stdout.read(4096):
                output += chunk
                if len(output) > limit:
                    output, truncated = output[:limit], True
                    process.kill()
                    break
            await process.wait()
    except TimeoutError:
        raise ToolError('Command timed out') from None
    finally:
        if process.returncode is None:
            process.kill()
            await process.wait()
    if process.returncode and not truncated:
        raise ToolError(f'Command failed with exit code {process.returncode}')
    return output.decode('utf-8', 'replace') + ('\n[output truncated]' if truncated else '')


class BearerAuth:
    """Reject every HTTP request that lacks the shared token."""

    def __init__(self, app, token):
        self.app, self.expected = app, b'Bearer ' + token.encode('ascii')

    async def __call__(self, scope, receive, send):
        if scope['type'] == 'lifespan':
            return await self.app(scope, receive, send)
        if scope['type'] != 'http':
            return
        supplied = [value for key, value in scope['headers'] if key == b'authorization']
        if len(supplied) == 1 and secrets.compare_digest(supplied[0], self.expected):
            return await self.app(scope, receive, send)
        await send({'type': 'http.response.start', 'status': 401,
                    'headers': [(b'www-authenticate', b'Bearer'), (b'content-length', b'0')]})
        await send({'type': 'http.response.body', 'body': b''})


def create_app(token, enabled, hosts, commands=COMMANDS):
    if len(token) < 32 or not token.isascii() or not token.isprintable() or ' ' in token:
        raise ValueError('TERMINAL_TOKEN must be at least 32 printable characters without spaces')
    if not enabled or not hosts:
        raise ValueError('TERMINAL_COMMANDS and TERMINAL_HOSTS must not be empty')
    unknown = sorted(set(enabled) - set(commands))
    if unknown:
        raise ValueError('Unknown commands: ' + ', '.join(unknown))

    server = FastMCP('genesis-terminal', stateless_http=True, json_response=True, max_request_body_size=65536,
                     transport_security=TransportSecuritySettings(allowed_hosts=hosts, allowed_origins=[]))
    slots = asyncio.Semaphore(MAX_PARALLEL)

    def register(name):
        description, argv = commands[name]

        async def diagnostic() -> str:
            async with slots:
                return await execute(argv)
        server.add_tool(diagnostic, name=name, description=description, structured_output=False,
                        annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=False))

    for name in dict.fromkeys(enabled):
        register(name)
    return BearerAuth(server.streamable_http_app(), token)


def from_environment():
    def items(key):
        return [item.strip() for item in os.environ.get(key, '').split(',') if item.strip()]
    return create_app(os.environ.get('TERMINAL_TOKEN', ''), items('TERMINAL_COMMANDS'), items('TERMINAL_HOSTS'))
