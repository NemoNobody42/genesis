"""How an agent talks is the owner's choice. It is added to its instructions and changes nothing else."""
import unittest

from test_boundary import CSRF, ServerCase, WorkerCase


class Personality(WorkerCase):
    async def saved(self, **more):
        self.assertEqual((await self.run_action("save", {**self.config(), **more})).status_code, 200)
        return self.worker.get("config")

    def system(self):
        return "\n".join(m["content"] for m in self.requests[-1]["messages"] if m["role"] == "system")

    async def test_it_reaches_the_model_and_survives_other_edits(self):
        await self.saved(persona="Dry and brief.")
        self.assertEqual((await self.saved(interval=60, task="Look"))["persona"], "Dry and brief.")
        with self.model({"role": "assistant", "content": "ok"}):
            await self.worker.generate("hello", None)
        self.assertIn("Dry and brief.", self.system())
        self.assertIn("never changes your job", self.system())
        await self.saved(persona="")
        with self.model({"role": "assistant", "content": "ok"}):
            await self.worker.generate("hello", None)
        self.assertNotIn("[Your personality", self.system())
        self.assertEqual((await self.run_action("save", {**self.config(), "persona": "x" * 1201})).status_code, 400)

    async def test_a_title_stays_and_shows_in_the_status(self):
        await self.saved(title=" Research ")
        self.assertEqual((await self.saved(interval=60, task="Look"))["title"], "Research")
        self.assertEqual((await self.run_action("status")).json()["title"], "Research")
        for bad in ("x" * 41, "two\nlines"):
            self.assertEqual((await self.run_action("save", {**self.config(), "title": bad})).status_code, 400)

    async def test_several_become_one(self):
        # Also before the agent is set up, and without touching anything it has.
        with self.model({"role": "assistant", "content": '<think>hm</think>\n"Warm,\n but brief."'}):
            r = await self.run_action("blend", dict(text="Warm.\nBlunt."))
        self.assertEqual(r.json(), {"text": "Warm, but brief."})
        self.assertEqual(self.requests[-1]["messages"][1]["content"], "Warm.\nBlunt.")
        self.assertIsNone(self.worker.get("config"))
        for bad in ("", " ", None, 5, "x" * 3001):
            self.assertEqual((await self.run_action("blend", dict(text=bad))).status_code, 400)
        for useless in (None, "", "x" * 1201):
            with self.model({"role": "assistant", "content": useless}):
                self.assertEqual((await self.run_action("blend", dict(text="Warm."))).status_code, 503)

    async def test_it_applies_without_a_review(self):
        await self.saved()
        before = self.worker.get("draft")
        await self.saved(persona="Warm.")
        self.assertEqual(self.worker.get("draft"), before)


class OwnVoice(ServerCase):
    async def test_one_agent_gets_its_own_voice(self):
        give = lambda **body: self.http.post("/api/voice/agent", json=body, headers=CSRF)
        self.assertEqual((await give(slot="0", voice="af_sky")).status_code, 401)
        await self.login()
        self.assertEqual((await give(slot="0", voice="af_sky")).json()["agents"], {"0": {"voice": "af_sky"}})
        for bad in (dict(slot="99", voice="x"), dict(slot="0", voice=3), dict(slot="0", voice="x" * 121), {}):
            self.assertEqual((await give(**bad)).status_code, 400)
        self.assertEqual((await give(slot="0", voice="")).json()["agents"], {})


if __name__ == "__main__":
    unittest.main()
