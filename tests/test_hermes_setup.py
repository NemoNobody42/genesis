"""Offline checks for hermes_setup.py. Live container results: delegations/outbox/004.md."""
import json
import pathlib
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
import hermes_setup  # noqa: E402

TOKEN = 'a1' * 32


def build(**changes):
    values = {'network': 'bot0', 'token': TOKEN, 'model_url': 'http://model.test/v1', 'model': 'qwen4',
              'model_key': 'fake-model-key', **changes}
    return hermes_setup.service(**values)


class HermesService(unittest.TestCase):
    def test_sync_restores_route_and_keeps_native_preferences(self):
        import os, tempfile, unittest.mock, yaml
        with tempfile.TemporaryDirectory() as folder:
            home = pathlib.Path(folder)
            path = home / "config.yaml"
            before = {"model":{"default":"custom","temperature":0.5},"mcp_servers":{"mine":{}},"skills":["notes"]}
            path.write_text(yaml.safe_dump(before))
            values = {k:v.replace("$$","$") for k,v in build()["environment"].items() if k.startswith("GENESIS_")}
            with unittest.mock.patch.dict(os.environ, values):
                exec(hermes_setup.SYNC[-1].replace("/opt/data",home.as_posix()),{})
            got = yaml.safe_load(path.read_text())
            self.assertEqual(got["model"]["temperature"],0.5)
            self.assertEqual(got["model"]["default"],"${GENESIS_MODEL}")
            self.assertEqual(set(got["mcp_servers"]),{"mine","genesis"})
            self.assertEqual(got["skills"],["notes"])
            self.assertEqual(yaml.safe_load((home/"config.yaml.before-genesis-sync").read_text()),before)

    def test_not_exposed_to_the_host(self):
        service = build()
        for key in ('ports', 'privileged', 'devices', 'network_mode', 'pid', 'cap_add', 'env_file'):
            self.assertNotIn(key, service)
        self.assertEqual(service['volumes'], ['hermes:/opt/data'])
        self.assertEqual(service['networks'], ['bot0'])
        self.assertNotIn('docker.sock', json.dumps(service))

    def test_container_is_restricted(self):
        service = build()
        self.assertEqual(service['user'], '10000:10000')
        self.assertTrue(service['read_only'])
        self.assertEqual(service['cap_drop'], ['ALL'])
        self.assertEqual(service['security_opt'], ['no-new-privileges:true'])

    def seed(self, folder, **env):
        """Run the start script's settings step against a temporary folder."""
        import os
        import unittest.mock
        try:
            import yaml  # noqa: F401
        except ImportError:
            self.skipTest('PyYAML is only in the Hermes image')
        home = pathlib.Path(folder)
        example = home / 'example.yaml'
        example.write_text('platform_toolsets:\n  cli: [hermes-cli]\n  telegram: [hermes-telegram]\nother: 1\n')
        code = hermes_setup.SEED.replace('/opt/data', home.as_posix()).replace(
            '/opt/hermes/cli-config.yaml.example', example.as_posix())
        values = {k: v.replace('$$', '$') for k, v in build()['environment'].items() if k.startswith('GENESIS_')}
        with unittest.mock.patch.dict(os.environ, values):
            exec(code, {})
        return yaml.safe_load((home / 'config.yaml').read_text())

    def test_first_start_turns_tools_off_and_later_choices_stay(self):
        # A missing entry means "all tools" in Hermes, so absence must fail too.
        import tempfile
        import yaml
        with tempfile.TemporaryDirectory() as folder:
            made = self.seed(folder)
            for surface in hermes_setup.SURFACES:
                self.assertIn(made['platform_toolsets'][surface], ([], ['genesis']), surface)
            path = pathlib.Path(folder, 'config.yaml')
            made['platform_toolsets']['cli'] = ['web']
            del made['platform_toolsets']['cron']
            made['mcp_servers']['mine'] = {'url': 'http://mine.test'}
            path.write_text(yaml.safe_dump(made))
            again = self.seed(folder)
            self.assertEqual(again['platform_toolsets']['cli'], ['web'])
            self.assertEqual(again['platform_toolsets']['cron'], ['genesis'])
            self.assertEqual(set(again['mcp_servers']), {'mine', 'genesis'})
            path.write_text('a: [')
            self.assertEqual(self.seed(folder)['platform_toolsets']['cli'], [])

    def test_startup_stops_if_the_policy_cannot_be_written(self):
        shell, flags, script = build()['entrypoint']
        self.assertEqual((shell, flags), ('/bin/sh', '-ec'))
        self.assertLess(script.index('config.yaml" && test -s'), script.index('exec '))
        self.assertNotIn(';', script)

    def test_values_cannot_change_the_policy(self):
        hostile = 'x"}, "platform_toolsets": {"api_server": ["terminal"]'
        self.assertEqual(build(model=hostile)['environment']['GENESIS_POLICY'], build()['environment']['GENESIS_POLICY'])
        self.assertEqual(build(model=hostile)['entrypoint'], build()['entrypoint'])

    def test_compose_does_not_expand_policy_or_script(self):
        service = build()
        for text in (service['environment']['GENESIS_DEFAULTS'], service['entrypoint'][2]):
            self.assertIn('$$', text)
            self.assertNotIn('$', text.replace('$$', ''))

    def test_rejects_weak_tokens_and_missing_values(self):
        for changes in ({'token': ''}, {'token': 'short'}, {'token': 'a' * 40 + '$'}, {'token': None},
                        {'model_url': ''}, {'model': ' '}, {'network': ''}):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                build(**changes)

    def test_model_key_is_optional(self):
        self.assertEqual(build(model_key=None)['environment']['GENESIS_MODEL_KEY'], '')


if __name__ == '__main__':
    unittest.main()
