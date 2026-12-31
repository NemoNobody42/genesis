from unittest.mock import patch
from test_boundary import WorkerCase


class GatewayTests(WorkerCase):
    async def test_each_gateway_handles_chat_and_excludes_uploads(self):
        for engine in ["hermes", "openclaw"]:
            self.worker.db.execute("DELETE FROM kv")
            config = self.config(engine=engine)
            with (
                patch.object(self.worker, "agent", engine),
                patch.dict(
                    self.worker.os.environ,
                    {"AGENT_TOKEN": "token", "AGENT_URL": "http://" + engine + "/v1"},
                ),
            ):
                self.assertEqual(
                    (await self.run_action("save", config)).status_code, 200
                )
                with self.model(dict(role="assistant", content="reply")):
                    await self.worker.run("text", None)
                    await self.worker.run("pdf", [{"type": "text", "text": "from PDF"}])
                self.assertIn("user", self.requests[-2])
                self.assertNotIn("user", self.requests[-1])
                self.assertNotIn("tools", self.requests[-1])
                self.assertEqual(self.requests[-1]["model"], "fake")
                self.assertNotIn("token", (await self.run_action("state")).text)

    async def test_unavailable_engine_is_rejected(self):
        self.assertEqual(
            (await self.run_action("save", self.config(engine="openclaw"))).status_code,
            400,
        )
