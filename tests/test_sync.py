"""Review before importing any settings from a gateway."""
import json
import time
from fastapi.responses import JSONResponse
from sync_config import differences
from test_boundary import CSRF, ServerCase


class ReviewTests(ServerCase):
    async def test_owner_scoped_refresh_and_confirm(self):
        agent = dict(engine="openclaw", gateway="openclaw", name="Original", busy=False)
        calls = []

        async def forward(slot, action, body):
            if action == "status":
                return JSONResponse(agent)
            calls.append((action,body))
            return JSONResponse(True)

        reviews = self.server.reviews
        reviews.forward = forward
        host = reviews.root / "engines-status.json"
        info = {"seen":time.time(),"can_sync":True}
        host.write_text(json.dumps(info))
        async def post(action, **kw):
            return await self.http.post("/api/sync",headers=CSRF,json=dict(slot="0",action=action,**kw))
        self.assertEqual((await post("scan")).status_code,401)
        await self.login()
        self.assertTrue((await post("scan")).json()["pending"])
        job = json.loads((reviews.root/"scan-0.json").read_text())
        endpoint = self.server.router.data["endpoints"][0]
        settings = dict(model="local/"+endpoint["model"],name="New name",skills="writing")
        info["snapshots"]={"0":{"id":job["id"],"settings":settings}}
        host.write_text(json.dumps(info))
        result=(await self.http.get("/api/sync?slot=0")).json()
        self.assertEqual(result["settings"],settings)
        self.assertEqual(result["accepted"],{})
        self.assertEqual(result["match"]["id"],endpoint["id"])
        self.assertEqual((await post("accept",revision="stale")).status_code,409)
        self.assertFalse(calls)
        self.assertFalse(self.server.router.data["bindings"])
        response=await post("accept",revision=result["revision"],bind=True)
        self.assertEqual(response.json()["accepted"],settings)
        self.assertEqual(calls[0][0],"sync-name")
        self.assertEqual(self.server.router.data["bindings"]["0"],endpoint["id"])
        self.assertEqual((await post("accept",revision=result["revision"])).status_code,409)
        reviews.clear("0")
        self.assertEqual((await self.http.get("/api/sync?slot=0")).json()["accepted"],{})

    def test_settings_genesis_wrote_are_not_changes(self):
        hermes = dict(model="genesis/genesis",provider="custom",tools="genesis")
        claw = dict(model="genesis/genesis",provider="genesis",heartbeat="0m",tools="session_status, genesis__*",
                    context_window="32768",max_tokens="2048")
        self.assertEqual(differences("hermes",hermes,{},"Sherlock"),[])
        self.assertEqual(differences("openclaw",claw,{},"Beau"),[])
        self.assertEqual(differences("hermes",{**hermes,"name":"Sherlock","tools":"genesis, web"},{},"Sherlock"),[])
        # An unreadable setting is unknown, not a change.
        self.assertEqual(differences("openclaw",{"model":"genesis/genesis"},{},"Beau"),[])

    def test_real_changes_are_still_shown(self):
        start = dict(model="genesis/genesis",provider="custom")
        self.assertEqual(differences("hermes",{**start,"model":"other/big","channels":"telegram"},{},"S"),
                         [dict(key="channels",before="",after="telegram"),
                          dict(key="model",before="genesis/genesis",after="other/big")])
        away = {**start,"model":"other/big"}
        self.assertEqual(differences("hermes",away,away,"S"),[])
        self.assertEqual(differences("hermes",start,away,"S"),[dict(key="model",before="other/big",after="genesis/genesis")])
        self.assertEqual(differences("hermes",{**start,"name":"New"},{},"S"),[dict(key="name",before="",after="New")])

    async def test_name_import_cannot_be_called_directly(self):
        await self.login()
        r=await self.http.post("/api/0/sync-name",json={"name":"bad"},headers=CSRF)
        self.assertEqual(r.status_code,403)

