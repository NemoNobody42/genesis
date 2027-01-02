"""What agents remember as facts, and how a wrong one is put right.

Modeled on Noesis. A fact is never just overwritten: a changed or forgotten one moves aside with the time and who did
it, so it can be undone. Only the owner can remove it for good.
"""

import asyncio
import json
import time

from fastapi import HTTPException

KEEP = 90 * 86400_000  # milliseconds that a replaced fact can be brought back
PARTS = ("a", "b", "c")


def triple(value):
    if not isinstance(value, dict) or set(value) != set(PARTS):
        raise HTTPException(400, "A fact needs a subject, a relationship and an object.")
    clean = {k: str(value[k])[:150].strip() for k in PARTS}
    if not all(clean.values()):
        raise HTTPException(400, "A fact needs a subject, a relationship and an object.")
    return clean


class Recollection:
    def __init__(self, graph):
        self.graph = graph  # called each time, so tests can replace it
        self.lock = asyncio.Lock()

    async def ask(self, slot, query, **values):
        # Only literal parameters are interpolated, never labels or Cypher expressions.
        params = "CYPHER " + " ".join(f"{k}={json.dumps(v, ensure_ascii=False)}" for k, v in values.items()) + " " if values else ""
        answer = await self.graph().execute_command("GRAPH.QUERY", "bot" + slot, params + query)
        return answer[1] if len(answer) > 1 else []

    async def add(self, slot, fact):
        await self.ask(slot, "MERGE (s:Fact {name:$a}) MERGE (o:Fact {name:$c}) MERGE (s)-[r:LINK {label:$b}]->(o) SET r.t=timestamp()", **fact)

    async def facts(self, slot, most=100):
        return await self.ask(slot, f"MATCH (s:Fact)-[r:LINK]->(o:Fact) RETURN s.name,r.label,o.name ORDER BY r.t DESC LIMIT {most}")

    async def past(self, slot):
        rows = await self.ask(slot, "MATCH (s:Fact)-[r:PAST]->(o:Fact) RETURN s.name,r.label,o.name,r.ended,r.who,r.next ORDER BY r.ended DESC LIMIT 20")
        return [dict(a=r[0], b=r[1], c=r[2], ended=int(r[3]) // 1000, who=r[4], next=json.loads(r[5]) if r[5] else None) for r in rows]

    async def change(self, slot, old, new, who):
        """Replace a fact, or forget it. Says which fact it was, or what it could have been."""
        async with self.lock:
            known = await self.facts(slot, 2000)
            plain = lambda parts: [" ".join(str(p).lower().split()) for p in parts]
            found = next((k for k in known if plain(k) == plain(old.values())), None)
            if not found:
                words = {w for p in old.values() for w in p.lower().split() if len(w) > 2}
                near = sorted(known, key=lambda k: -sum(w in " ".join(k).lower() for w in words))[:6]
                return dict(changed=False, similar=[k for k in near if any(w in " ".join(k).lower() for w in words)])
            old = dict(zip(PARTS, found))
            if new == old:
                return dict(changed=True, was=found)
            await self.ask(slot, "MATCH (s:Fact {name:$a})-[r:LINK {label:$b}]->(o:Fact {name:$c}) MERGE (s)-[p:PAST {label:$b}]->(o) "
                "SET p.t=r.t, p.ended=timestamp(), p.who=$who, p.next=$next DELETE r", **old, who=who, next=json.dumps(new, ensure_ascii=False) if new else "")
            if new:
                await self.add(slot, new)
            await self.ask(slot, "MATCH ()-[r:PAST]->() WHERE r.ended < $before DELETE r", before=int(time.time() * 1000) - KEEP)
            await self.tidy(slot)
            return dict(changed=True, was=found)

    async def undo(self, slot, old):
        async with self.lock:
            was = next((p for p in await self.past(slot) if all(p[k] == old[k] for k in PARTS)), None)
            if not was:
                raise HTTPException(404, "This change can no longer be undone.")
            await self.ask(slot, "MATCH (s:Fact {name:$a})-[p:PAST {label:$b}]->(o:Fact {name:$c}) MERGE (s)-[r:LINK {label:$b}]->(o) SET r.t=p.t DELETE p", **old)
            if was["next"] and was["next"] != old:
                await self.ask(slot, "MATCH (:Fact {name:$a})-[r:LINK {label:$b}]->(:Fact {name:$c}) DELETE r", **was["next"])
            await self.tidy(slot)

    async def purge(self, slot, old):
        async with self.lock:
            await self.ask(slot, "MATCH (:Fact {name:$a})-[p:PAST {label:$b}]->(:Fact {name:$c}) DELETE p", **old)
            await self.tidy(slot)

    async def learn(self, slot, fact, t):
        """A fact from an old chat. It keeps the age of that chat, and one the agent knows or was told to forget stays as it is."""
        async with self.lock:
            if await self.ask(slot, "MATCH (:Fact {name:$a})-[r:LINK|PAST {label:$b}]->(:Fact {name:$c}) RETURN 1 LIMIT 1", **fact):
                return dict(new=False)
            await self.ask(slot, "MERGE (s:Fact {name:$a}) MERGE (o:Fact {name:$c}) MERGE (s)-[r:LINK {label:$b}]->(o) SET r.t=$t", **fact, t=t)
            return dict(new=True)

    async def unlearn(self, slot, facts):
        async with self.lock:
            for fact in facts:
                await self.ask(slot, "MATCH (:Fact {name:$a})-[r:LINK {label:$b}]->(:Fact {name:$c}) DELETE r", **fact)
            await self.tidy(slot)

    async def tidy(self, slot):
        """Names nothing refers to any more."""
        await self.ask(slot, "MATCH (n:Fact) WHERE NOT (n)-[]-() DELETE n")

    async def use(self, slot, body):
        if body in ({}, {"all": True}):
            return await self.facts(slot, 2000 if body else 100)  # an agent looks through all it knows, the page shows the newest
        if body == {"past": True}:
            return await self.past(slot)
        if set(body) == {"change", "to", "who"}:
            return await self.change(slot, triple(body["change"]), triple(body["to"]) if body["to"] else None, "agent" if body["who"] == "agent" else "owner")
        if set(body) == {"undo"}:
            return await self.undo(slot, triple(body["undo"])) or True
        if set(body) == {"purge"}:
            return await self.purge(slot, triple(body["purge"])) or True
        if set(body) == {"learn", "t"} and type(body["t"]) is int:
            return await self.learn(slot, triple(body["learn"]), body["t"])
        if set(body) == {"unlearn"} and isinstance(body["unlearn"], list):
            return await self.unlearn(slot, [triple(f) for f in body["unlearn"][:200]]) or True
        await self.add(slot, triple(body))
        return True
