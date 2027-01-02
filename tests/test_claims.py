import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import claims
from test_boundary import WorkerCase


class Words(unittest.TestCase):
    def test_claims(self):
        for said in ("I've saved that to your notes.", "Done. Saved!", "I have just sent the email to Ann.", "The reminder is now scheduled for 5.", "Sure. I've added milk to the list.",
                     "I’ve turned off the kitchen light.", "I have successfully deleted the file.", "I just emailed them.", "**Sent.** Anything else?", "I've set a reminder for 9."):
            self.assertTrue(claims.unbacked(said), said)

    def test_plain_talk(self):
        for said in ("Everything is saved.", "I saved it on Monday.", "I've already sent it earlier.", "Once I've saved it, I'll tell you.", "Shall I send it?", "I can save that for you.",
                     'The page says "I have sent the form."', "```\nI've saved it\n```", "> I've sent it", "I've read the letter. It is about rent.", "The file was created in 2019.", "I have not sent anything.",
                     "If I've created confusion, sorry.", "", None):
            self.assertIsNone(claims.unbacked(said), said)


class InChat(WorkerCase):
    async def ask(self, *replies, origin="chat"):
        self.worker.put("config", self.config(engine="genesis", connectors=[], sky=False, interval=0, task="", timezone="UTC"))
        self.worker.put("approved", True)
        self.worker.put("active", True)
        said = [r if isinstance(r, dict) else dict(role="assistant", content=r) for r in replies]
        with self.model(*said):
            return await self.worker.generate("Note that I like tea", None, origin)

    def told(self):
        return sum("[Status from Resonance" in str(m["content"]) for m in self.requests[-1]["messages"])

    async def test_told_once_and_then_delivered(self):
        self.assertEqual("I have not saved it.", await self.ask("I've saved that.", "I have not saved it."))
        self.assertEqual((2, 1), (len(self.requests), self.told()))
        self.requests.clear()
        self.assertEqual("I've saved that.", await self.ask("I've saved that."))
        self.assertEqual((2, 1), (len(self.requests), self.told()))
        self.assertIn("no tool did that", self.worker.db.execute("SELECT text FROM logs ORDER BY id DESC LIMIT 1").fetchone()[0])

    async def test_looking_something_up_is_not_doing_it(self):
        await self.ask(self.tool_call("calculate", dict(expression="1+1")), "I've saved that.", "Sorry, not saved.")
        self.assertEqual(1, self.told())

    async def test_backed_by_a_tool(self):
        note = self.tool_call("write_note", dict(name="Tea", text="Likes tea"))
        self.assertEqual("I've saved that.", await self.ask(note, "I've saved that."))
        self.assertEqual((2, 0), (len(self.requests), self.told()))

    async def test_a_failed_tool_backs_nothing(self):
        with mock.patch.object(self.worker.drive, "use", side_effect=ValueError):
            await self.ask(self.tool_call("write_note", dict(name="Tea", text="Likes tea")), "I've saved that.", "It did not work.")
        self.assertEqual(1, self.told())

    async def test_an_approved_action_counts(self):
        self.assertEqual("I've sent it.", await self.ask("I've sent it.", origin="result"))
        self.assertEqual(1, len(self.requests))


if __name__ == "__main__":
    unittest.main()
