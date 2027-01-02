import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from fastapi import HTTPException
from recollection import Recollection
from test_boundary import WorkerCase

OLD, NEW = dict(a="Boiler", b="built in", c="2018"), dict(a="Boiler", b="built in", c="2019")


class GraphTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.asked, self.known, self.old = [], [["Boiler", "built in", "2018"], ["Cat", "named", "Mo"]], []

        async def command(_, name, query):
            self.asked.append(query)
            return [[], self.known if "r:LINK]->(o:Fact) RETURN" in query else self.old if "RETURN s.name,r.label,o.name,r.ended" in query else [], []]

        self.book = Recollection(lambda: mock.Mock(execute_command=command))

    async def test_change_moves_the_old_fact_aside(self):
        done = await self.book.use("0", dict(change=dict(a="boiler ", b="Built  in", c="2018"), to=NEW, who="agent"))
        self.assertTrue(done["changed"])
        moved = next(q for q in self.asked if "PAST {label:$b}" in q)
        self.assertIn('a="Boiler"', moved)
        self.assertIn('who="agent"', moved)
        self.assertTrue(any("MERGE (s)-[r:LINK" in q and 'c="2019"' in q for q in self.asked))

    async def test_unknown_fact_changes_nothing(self):
        done = await self.book.use("0", dict(change=dict(a="Boiler", b="year", c="2018"), to=None, who="agent"))
        self.assertEqual(dict(changed=False, similar=[["Boiler", "built in", "2018"]]), done)
        self.assertEqual(1, len(self.asked))

    async def test_undo(self):
        with self.assertRaises(HTTPException):
            await self.book.use("0", dict(undo=OLD))
        self.old = [["Boiler", "built in", "2018", 5000, "agent", '{"a":"Boiler","b":"built in","c":"2019"}']]
        await self.book.use("0", dict(undo=OLD))
        self.assertTrue(any("DELETE r" in q and 'c="2019"' in q for q in self.asked))

    async def test_facts_from_old_chats(self):
        self.assertEqual(await self.book.use("0", dict(learn=NEW, t=5)), dict(new=True))
        self.assertIn("t=5", self.asked[-1])
        await self.book.use("0", dict(unlearn=[NEW]))
        self.assertTrue(any("DELETE r" in q and 'c="2019"' in q for q in self.asked))
        self.book.ask = mock.AsyncMock(return_value=[[1]])  # known, or forgotten on purpose
        self.assertEqual(await self.book.use("0", dict(learn=NEW, t=5)), dict(new=False))
        self.assertEqual(self.book.ask.await_count, 1)

    async def test_values_stay_values(self):
        await self.book.use("0", dict(a='x"}) DETACH DELETE n //', b="b", c="c"))
        self.assertTrue(self.asked[-1].startswith('CYPHER a="x\\"}) DETACH DELETE n //" b="b"'))
        for bad in (dict(a="x", b="", c="y"), dict(change="x", to=None, who="owner"), dict(purge=dict(a=1))):
            with self.assertRaises(HTTPException):
                await self.book.use("0", bad)


class AgentTests(WorkerCase):
    async def test_agent_corrects_and_cannot_delete_for_good(self):
        await self.run_action("save", self.config())
        self.worker.memory = mock.AsyncMock(return_value=dict(changed=True, was=["Boiler", "built in", "2018"]))
        said = await self.worker.correct(dict(subject="Boiler", relationship="built in", object="2018", new_object="2019"))
        self.worker.memory.assert_awaited_with(dict(change=OLD, to=NEW, who="agent"))
        self.assertIn("2018", said)
        await self.worker.correct(dict(subject="Boiler", relationship="built in", object="2018"))
        self.assertIsNone(self.worker.memory.await_args.args[0]["to"])
        self.assertEqual(200, (await self.run_action("graph", dict(change=OLD, to=None))).status_code)
        self.assertEqual("owner", self.worker.memory.await_args.args[0]["who"])
        self.assertEqual(400, (await self.run_action("graph", dict(change=OLD, to=None, who="agent"))).status_code)
        self.assertEqual(400, (await self.run_action("graph", dict(reset=True))).status_code)


if __name__ == "__main__":
    unittest.main()
