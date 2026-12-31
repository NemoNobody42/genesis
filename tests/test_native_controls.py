import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import native_controls
import native_tools


def reply(value):
    data = value if isinstance(value, bytes) else json.dumps(value).encode()
    return patch("native_controls.subprocess.run", return_value=SimpleNamespace(stdout=data))


class Host(unittest.TestCase):
    """What the host accepts from an engine, without starting one."""

    def read(self, value, engine="openclaw"):
        with reply(value):
            return native_controls.read(["dc"], ".", {}, "1", engine)

    def test_catalog(self):
        got = self.read({"web_fetch": True, "temperature": None, "tools": {"exec": False, "read": True}})
        rows = {r["id"]: r for r in got["catalog"]}
        self.assertEqual((rows["exec"]["enabled"], rows["read"]["enabled"], rows["ls"]["enabled"]), (False, True, None))
        self.assertNotIn("web_fetch", rows)
        self.assertIn("no browser", rows["browser"]["note"])

    def test_rejects_unexpected_replies(self):
        for bad in (
            {}, [], {"tools": []}, {"tools": {"made_up": True}}, {"tools": {"exec": "yes"}},
            {"tools": {}, "path": "/x"}, {"tools": {}, "temperature": 9}, b"x" * 9000,
        ):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                self.read(bad)

    def test_apply_must_be_confirmed(self):
        with reply({"tools": {"exec": False}}), self.assertRaises(ValueError):
            native_controls.apply(["dc"], ".", {}, "1", "openclaw", {"tools": {"exec": True}})
        for changes in ({}, {"tools": {"terminal": True, "exec": True}}, {"tools": {"exec": True}, "shell": True}):
            with reply({"tools": {}}) as run, self.assertRaises(ValueError):
                native_controls.apply(["dc"], ".", {}, "1", "hermes", changes)
            run.assert_not_called()

    def test_lists_are_consistent(self):
        for engine in ("openclaw", "hermes", "genesis"):
            ids = native_tools.ids(engine)
            self.assertEqual(len(ids), len(set(ids)))
            state = dict.fromkeys(ids, False)
            self.assertLess(len(json.dumps(state)), 8192)
            for row in native_tools.catalog(engine, state):
                self.assertTrue(row["name"] and row["description"] and row["group"])


@unittest.skipUnless(os.getenv("GENESIS_TEST_ENGINES") == "1", "opt-in pinned image test")
class Pinned(unittest.TestCase):
    """The real edit programs inside disposable copies of the real images."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)

    def run_in(self, engine, content, changes=None):
        import hermes_setup
        import openclaw_setup

        image, name, target = (
            (openclaw_setup.IMAGE, "openclaw.json", "/cfg")
            if engine == "openclaw"
            else (hermes_setup.IMAGE, "config.yaml", "/opt/data")
        )
        self.file = self.dir / name
        if content is not None:
            self.file.write_text(content if isinstance(content, str) else json.dumps(content), encoding="utf-8")
        real = subprocess.run

        def disposable(cmd, **kwargs):
            kwargs["timeout"] = 90
            return real(
                ["docker", "run", "--rm", "-i", "--pull=never", "--network=none", "--user", "0",
                 "-v", f"{self.dir}:{target}", "-e", f"OPENCLAW_CONFIG_PATH=/cfg/{name}",
                 "--entrypoint", cmd[4], image, *cmd[5:]], **kwargs)

        with patch("native_controls.subprocess.run", side_effect=disposable):
            args = (["dc"], ".", {}, "1", engine)
            return native_controls.apply(*args, changes) if changes else native_controls.read(*args)

    def on(self, result):
        return {r["id"] for r in result["catalog"] if r["enabled"]}

    def saved(self):
        return json.loads(self.file.read_text(encoding="utf-8"))

    def openclaw(self, tools, **extra):
        return {
            "agents": {"defaults": {"model": {"primary": "genesis/qwen"}}, "entries": {"main": {}}},
            "tools": tools, **extra,
        }

    def test_ids_match_the_images(self):
        import hermes_setup
        import openclaw_setup

        text = subprocess.run(
            ["docker", "run", "--rm", "--network=none", "--entrypoint", "sh", openclaw_setup.IMAGE, "-c",
             "cat /app/dist/core-tool-facts-*.mjs /app/dist/automations-tool-name-*.mjs"],
            capture_output=True, text=True, encoding="utf-8", check=True, timeout=90).stdout
        self.assertEqual([i for i in native_tools.ids("openclaw") if f"`{i}`" not in text], [])
        text = subprocess.run(
            ["docker", "run", "--rm", "--network=none", "--entrypoint", "sh", hermes_setup.IMAGE, "-c",
             "sed -n '/^CONFIGURABLE_TOOLSETS/,/^]/p' /opt/hermes/tools/toolsets.py"],
            capture_output=True, text=True, encoding="utf-8", check=True, timeout=90).stdout
        self.assertEqual([i for i in native_tools.ids("hermes") if f'"{i}"' not in text], [])

    def test_openclaw(self):
        first = {"allow": ["session_status", "genesis__*"], "elevated": {"enabled": False}}
        got = self.run_in("openclaw", self.openclaw(first))
        self.assertEqual(self.on(got), {"session_status"})
        self.assertEqual((got["web_fetch"], got["web_search"]), (False, False))
        got = self.run_in("openclaw", None, {"web_fetch": True, "tools": {"write": True, "exec": True}})
        self.assertEqual(self.on(got), {"session_status", "write", "exec"})
        tools = self.saved()["tools"]
        # "write" would also have granted apply_patch. The owner did not ask for that.
        self.assertEqual(tools["deny"], ["apply_patch"])
        self.assertEqual(tools["fs"], {"workspaceOnly": True})
        self.assertIn("genesis__*", tools["allow"])
        self.assertEqual(tools["elevated"], {"enabled": False})
        got = self.run_in("openclaw", None, {"tools": {"apply_patch": True, "exec": False, "session_status": False}})
        self.assertEqual(self.on(got), {"write", "apply_patch"})
        self.assertNotIn("deny", self.saved()["tools"])
        self.assertTrue((self.dir / "openclaw.json.before-genesis-controls").exists())

    def test_openclaw_custom_rules_are_left_alone(self):
        for tools in ({"profile": "full"}, {"allow": ["*"]}, {"allow": ["group:fs"]}, {}):
            content = self.openclaw(tools)
            got = self.run_in("openclaw", content)
            self.assertTrue(all(r["enabled"] is None for r in got["catalog"]))
            with self.assertRaises(subprocess.CalledProcessError):
                self.run_in("openclaw", content, {"tools": {"exec": True}})
            self.assertEqual(self.saved(), content)

    def test_hermes(self):
        text = "# kept\nplatform_toolsets:\n  api_server: [genesis]\n  cron: [genesis]\nmcp_servers:\n  genesis: {url: http://x}\n"
        got = self.run_in("hermes", text)
        self.assertEqual((self.on(got), got["web"]), (set(), False))
        got = self.run_in("hermes", None, {"web": True, "tools": {"terminal": True, "browser": True}})
        self.assertEqual((self.on(got), got["web"]), ({"terminal", "browser"}, True))
        saved = self.file.read_text(encoding="utf-8")
        self.assertIn("# kept", saved)
        self.assertIn("cron: [genesis]", saved)
        got = self.run_in("hermes", None, {"tools": {"terminal": False}})
        self.assertEqual(self.on(got), {"browser"})

    def test_hermes_bundles_are_left_alone(self):
        text = "platform_toolsets:\n  api_server: [hermes-cli]\nmcp_servers:\n  genesis: {url: http://x}\n"
        got = self.run_in("hermes", text)
        self.assertTrue(all(r["enabled"] is None for r in got["catalog"]))
        with self.assertRaises(subprocess.CalledProcessError):
            self.run_in("hermes", text, {"tools": {"terminal": True}})
        self.assertEqual(self.file.read_text(encoding="utf-8"), text)


if __name__ == "__main__":
    unittest.main()
