import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import questions
from firewall import Refused
from test_boundary import WorkerCase

DONE = {"role": "assistant", "content": "Done."}
ASKED = dict(question="Which one?", choices=["Red", " Blue ", "Red"])


class Questions(WorkerCase):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        await self.run_action("save", self.config())
        self.worker.put("active", True)
        self.worker.put("approved", True)
        self.worker.put("onboarding", False)

    def names(self, n):
        return {t["function"]["name"] for t in self.requests[n].get("tools", [])}

    async def test_asking_ends_the_task_and_an_answer_closes_it(self):
        with self.model(self.tool_call("ask_owner", ASKED), DONE):
            await self.worker.run("Paint it", None, "chat")
            last = (await self.run_action("state")).json()["messages"][-1]
            self.assertEqual(("Which one?", ["Red", "Blue"]), (last["text"], last["choices"]))
            self.assertEqual(1, len(self.requests))
            self.assertTrue(self.worker.newest()["asks"])
            await self.worker.run("Blue", None, "chat")
        messages = (await self.run_action("state")).json()["messages"]
        self.assertEqual("Which one?\n\nChoices: Red / Blue", messages[1]["text"])
        self.assertFalse(any(m["choices"] for m in messages))
        self.assertIn("Choices: Red / Blue", str(self.requests[1]["messages"]))

    async def test_a_goal_rests_until_the_answer(self):
        goal = self.worker.drive.add("Paint the house", ["Pick a color"])
        text = self.worker.drive.sit(goal["id"])
        with self.model(self.tool_call("ask_owner", ASKED), DONE):
            await self.worker.run(text, None, "goal")
            self.assertEqual("blocked", self.worker.drive.all()[0]["state"])
            await self.worker.run("Camera", None, "scheduled")  # not an answer
            self.assertEqual("blocked", self.worker.drive.all()[0]["state"])
            await self.worker.run("Red", None, "chat")
        self.assertEqual("working", self.worker.drive.all()[0]["state"])

    async def test_nobody_is_asked_from_a_schedule(self):
        with self.model(DONE):
            await self.worker.run("Check the mail", None, "scheduled")
            self.assertNotIn("ask_owner", self.names(0))
            self.worker.put("tools_off", ["ask_owner"])
            await self.worker.run("Hi", None, "chat")
            self.assertNotIn("ask_owner", self.names(1))
        self.worker.desk.begin("scheduled")
        with self.assertRaises(Refused):
            self.worker.desk.use(ASKED)

    async def test_an_engine_asks_with_its_reply(self):
        self.worker.desk.begin("chat")
        self.assertIn("ask_owner", [i["name"] for i in await self.worker.engine_listing()])
        self.assertIn("Which one?", await self.worker.engine_use("ask_owner", ASKED))
        ident = self.worker.reply("Which one?")
        self.assertEqual(["Red", "Blue"], self.worker.desk.choices(ident))

    def test_bad_questions(self):
        for bad in ({}, dict(question="x", choices=["one"]), dict(question="x", choices="ab"), dict(question=" ", choices=["a", "b"]), dict(question="x", choices=["a", "b" * 121])):
            with self.assertRaises(Refused):
                questions.checked(bad)


if __name__ == "__main__":
    unittest.main()
