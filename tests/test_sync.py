"""Review before importing any settings from a gateway."""
import json
import time
from fastapi.responses import JSONResponse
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

    async def test_name_import_cannot_be_called_directly(self):
        await self.login()
        r=await self.http.post("/api/0/sync-name",json={"name":"bad"},headers=CSRF)
        self.assertEqual(r.status_code,403)

