"""Tests for the terminal service. Run from terminal/: python -m unittest -v"""
import asyncio
import importlib.util
import pathlib
import sys
import time
import unittest
from unittest import mock

import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client
from mcp.server.fastmcp.exceptions import ToolError

import terminal_service as service

TOKEN = 'fake-terminal-token-for-tests-0123456789'
HOST = 'terminal:8000'
FAKE = {'hello': ('Say hello.', (sys.executable, '-c', 'print("hello")')),
        'broken': ('Fail.', (sys.executable, '-c', 'import sys; print("secret detail"); sys.exit(3)'))}


def python(code):
    return (sys.executable, '-c', code)


class Execute(unittest.IsolatedAsyncioTestCase):
    async def test_output_is_capped(self):
        out = await service.execute(python('print("x" * 100000)'), limit=100)
        self.assertEqual(out, 'x' * 100 + '\n[output truncated]')

    async def test_endless_output_is_stopped(self):
        out = await service.execute(python('while True: print("x" * 1000)'), limit=100)
        self.assertTrue(out.endswith('[output truncated]'))

    async def test_timeout_kills_the_command(self):
        begin = time.monotonic()
        with self.assertRaisesRegex(ToolError, 'timed out'):
            await service.execute(python('import time; time.sleep(30)'), timeout=1)
        self.assertLess(time.monotonic() - begin, 10)

    async def test_cancellation_kills_the_command(self):
        created = []
        real = asyncio.create_subprocess_exec

        async def spy(*args, **kwargs):
            created.append(await real(*args, **kwargs))
            return created[0]
        with mock.patch.object(asyncio, 'create_subprocess_exec', spy):
            task = asyncio.create_task(service.execute(python('import time; time.sleep(30)')))
            while not created:
                await asyncio.sleep(0.01)
            task.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await task
        self.assertIsNotNone(created[0].returncode)

    async def test_child_does_not_inherit_the_token(self):
        with mock.patch.dict('os.environ', TERMINAL_TOKEN=TOKEN):
            out = await service.execute(python('import os; print(dict(os.environ))'))
        self.assertNotIn(TOKEN, out)

    async def test_shell_syntax_is_literal(self):
        out = await service.execute((*python('import sys; print(sys.argv[1])'), '$(id); echo no | cat'))
        self.assertEqual(out.strip(), '$(id); echo no | cat')


class Configuration(unittest.TestCase):
    def test_startup_fails_closed(self):
        for token, enabled, hosts in (('', ['hello'], [HOST]), ('short', ['hello'], [HOST]),
                                      (TOKEN + '\n', ['hello'], [HOST]), (TOKEN, [], [HOST]),
                                      (TOKEN, ['hello'], []), (TOKEN, ['hello', 'bash'], [HOST])):
            with self.subTest(token=token, enabled=enabled, hosts=hosts), self.assertRaises(ValueError):
                service.create_app(token, enabled, hosts, FAKE)

    def test_empty_environment_is_rejected(self):
        with mock.patch.dict('os.environ', clear=True), self.assertRaises(ValueError):
            service.from_environment()

    def test_builtin_commands_are_fixed_and_have_no_shell(self):
        for name, (_, argv) in service.COMMANDS.items():
            with self.subTest(name=name):
                self.assertIsInstance(argv, tuple)
                self.assertTrue(argv[0].startswith(('/bin/', '/usr/bin/')))
                self.assertNotIn(argv[0].rsplit('/', 1)[1], ('sh', 'bash', 'dash', 'env', 'python', 'python3'))


class ServiceCase(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.app = service.create_app(TOKEN, ['hello', 'broken'], [HOST], FAKE)
        # Run the ASGI lifespan, which starts the MCP session manager.
        inbox, outbox = asyncio.Queue(), asyncio.Queue()
        task = asyncio.create_task(self.app({'type': 'lifespan', 'asgi': {'version': '3.0'}}, inbox.get, outbox.put))
        await inbox.put({'type': 'lifespan.startup'})
        self.assertEqual((await outbox.get())['type'], 'lifespan.startup.complete')

        async def stop():
            await inbox.put({'type': 'lifespan.shutdown'})
            await task
        self.addAsyncCleanup(stop)

    def client(self, token=TOKEN, host=HOST):
        return httpx.AsyncClient(transport=httpx.ASGITransport(app=self.app), base_url='http://' + host,
                                 headers={'Authorization': ('Bearer ' + token).encode()} if token else {})

    async def post(self, client, **headers):
        body = {'jsonrpc': '2.0', 'id': 1, 'method': 'tools/list'}
        return await client.post('/mcp', json=body, headers={'Accept': 'application/json, text/event-stream', **headers})


class Service(ServiceCase):
    async def test_requests_without_the_token_are_rejected(self):
        for token in ('', 'wrong', TOKEN[:-1], TOKEN + 'x', '\u00e9' * 40):
            async with self.client(token) as client:
                with self.subTest(token=token):
                    self.assertEqual((await self.post(client)).status_code, 401)
                    self.assertEqual((await client.get('/anything')).status_code, 401)

    async def test_unexpected_host_and_browser_origin_are_rejected(self):
        async with self.client(host='evil.test') as client:
            self.assertEqual((await self.post(client)).status_code, 421)
        async with self.client() as client:
            self.assertEqual((await self.post(client, Origin='http://evil.test')).status_code, 403)
            self.assertEqual((await self.post(client)).status_code, 200)

    async def test_mcp_client_can_only_run_enabled_commands(self):
        async with self.client() as http, streamable_http_client(f'http://{HOST}/mcp', http_client=http) as (r, w, _), \
                ClientSession(r, w) as session:
            await session.initialize()
            tools = (await session.list_tools()).tools
            self.assertEqual([t.name for t in tools], ['hello', 'broken'])
            self.assertTrue(all(not t.inputSchema.get('properties') for t in tools))
            result = await session.call_tool('hello', {'command': 'id', 'args': ['; id']})
            self.assertEqual((result.isError, result.content[0].text.strip()), (False, 'hello'))
            failed = await session.call_tool('broken', {})
            self.assertTrue(failed.isError)
            self.assertNotIn('secret detail', failed.content[0].text)
            for name in ('bash', 'disk_usage', 'hello; id'):
                self.assertTrue((await session.call_tool(name, {})).isError, name)


@unittest.skipUnless((pathlib.Path(__file__).parents[1] / 'integrations.py').exists(), 'Resonance source not present')
class ResonanceCompatibility(ServiceCase):
    async def test_genesis_connector_lists_and_runs_approved_commands(self):
        source = pathlib.Path(__file__).parents[1] / 'integrations.py'
        spec = importlib.util.spec_from_file_location('genesis_integrations', source)
        genesis = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(genesis)
        connector = {'kind': 'mcp', 'url': f'http://{HOST}/mcp', 'token': TOKEN, 'allow': ['hello']}
        real, app = httpx.AsyncClient, self.app
        with mock.patch.object(genesis.httpx, 'AsyncClient',
                               lambda **kw: real(transport=httpx.ASGITransport(app=app), **kw)):
            self.assertEqual([t['function']['name'] for t in await genesis.call(connector)], ['hello'])
            self.assertIn('hello', await genesis.call(connector, 'hello', {}))
            with self.assertRaises(PermissionError):
                await genesis.call(connector, 'broken', {})


if __name__ == '__main__':
    unittest.main()
