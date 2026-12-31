"""Run with GENESIS_TEST_SNAPSHOTS=1 to exercise the two local pinned images."""

import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import engine_snapshot


def read(slot="1", engine="openclaw"):
    return engine_snapshot.snapshot(["docker", "compose"], ".", {}, slot, engine)


class Snapshot(unittest.TestCase):
    @patch("engine_snapshot.subprocess.run")
    def test_boundaries(self, run):
        for slot, engine in [
            ("32", "hermes"),
            ("01", "hermes"),
            ("-T", "hermes"),
            (1, "openclaw"),
            ("1", "console"),
            ("1", []),
        ]:
            self.assertEqual(read(slot, engine), {})
        run.assert_not_called()
        run.return_value.stdout = b'{"name":"Pilot","model":"qwen/qwen4"}'
        self.assertEqual(read()["name"], "Pilot")
        self.assertEqual(
            run.call_args.args[0][2:7], ["exec", "-T", "openclaw", "node", "-e"]
        )
        self.assertEqual(run.call_args.kwargs["stderr"], subprocess.DEVNULL)
        read("0", "hermes")
        self.assertEqual(run.call_args.args[0][4], "hermes-0")

    @patch("engine_snapshot.subprocess.run")
    def test_reject_malformed_or_unsafe_output(self, run):
        for output in [
            "not json",
            "[]",
            '{"token":"no"}',
            '{"model":"https://example"}',
            '{"skills":["bad"]}',
            '{"provider":"$KEY"}',
            '{"model":"localhost:8080/v1"}',
            '{"name":"sk-private"}',
            '{"max_tokens":"3e5"}',
            '{"temperature":0.5}',
            '{"tools":"oops\\nurl"}',
            json.dumps({"model": "ab/" * 100}),
            " " * 8192 + '{"name":"Pilot"}',
        ]:
            run.return_value.stdout = output.encode()
            self.assertEqual(read(), {})
        run.side_effect = subprocess.TimeoutExpired("docker", 1)
        self.assertEqual(read(), {})


@unittest.skipUnless(
    os.getenv("GENESIS_TEST_SNAPSHOTS") == "1", "opt-in pinned image test"
)
class Pinned(unittest.TestCase):
    def extract(self, engine, content):
        import hermes_setup
        import openclaw_setup

        image, target = (
            (openclaw_setup.IMAGE, "/config.json")
            if engine == "openclaw"
            else (hermes_setup.IMAGE, "/opt/data/config.yaml")
        )
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "fixture"
            path.write_text(content, encoding="utf-8")
            path.chmod(0o644)
            real_run = subprocess.run

            def disposable(cmd, **kwargs):
                return real_run(
                    [
                        "docker",
                        "run",
                        "--rm",
                        "--pull=never",
                        "--network=none",
                        "--read-only",
                        "--mount",
                        f"type=bind,src={path},dst={target},readonly",
                        "-e",
                        "OPENCLAW_CONFIG_PATH=/config.json",
                        "-e",
                        "GENESIS_MODEL=genesis",
                        "-e",
                        "GENESIS_MODEL_KEY=PRIVATE",
                        "--entrypoint",
                        cmd[5],
                        image,
                        *cmd[6:],
                    ],
                    **kwargs,
                )

            with patch("engine_snapshot.subprocess.run", side_effect=disposable):
                return read("1", engine)

    def test_openclaw(self):
        values = self.extract(
            "openclaw",
            """{
          agents:{list:[{name:'Other'}, {default:true,identity:{name:'Pilot'}}],
            defaults:{model:{primary:'genesis/genesis'},heartbeat:{every:'0m'}}},
          channels:{discord:{token:'PRIVATE'},slack:{enabled:false}},
          models:{providers:{genesis:{apiKey:'PRIVATE',baseUrl:'http://private',
            models:[{id:'genesis',contextWindow:32768,maxTokens:2048}]}}},
          skills:{entries:{weather:{apiKey:'PRIVATE'}}},
          tools:{allow:['genesis__*','session_status','http://private']},
        }""",
        )
        self.assertEqual(
            values,
            {
                "name": "Pilot",
                "model": "genesis/genesis",
                "provider": "genesis",
                "heartbeat": "0m",
                "channels": "discord",
                "context_window": "32768",
                "max_tokens": "2048",
                "skills": "weather",
                "tools": "genesis__*, session_status",
            },
        )

    def test_hermes(self):
        values = self.extract(
            "hermes",
            """
agent: {name: Pilot}
model:
  default: '${GENESIS_MODEL}'
  provider: custom
  api_key: '$GENESIS_MODEL_KEY'
  base_url: 'http://private'
  temperature: 0.0
  context_length: 8192
platform_toolsets: {api_server: [genesis, web], cli: [terminal]}
platforms: {telegram: {token: PRIVATE}}
skills: {enabled: [weather]}
""",
        )
        self.assertEqual(
            values,
            {
                "name": "Pilot",
                "model": "genesis/genesis",
                "provider": "custom",
                "temperature": "0.0",
                "context_window": "8192",
                "tools": "genesis, web",
                "channels": "telegram",
                "skills": "weather",
            },
        )
        self.assertEqual(self.extract("hermes", "model: '$GENESIS_MODEL_KEY'"), {})
