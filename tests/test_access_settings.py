import json
import time
from fastapi.responses import JSONResponse
from test_boundary import CSRF, ServerCase
from engines import valid_job, valid_controls
import access_settings
import native_tools


class Access(ServerCase):
    def setUp(self):
        super().setUp()
        self.agent = dict(name="A",engine="openclaw",gateway="openclaw",busy=False)
        self.calls = []
        self.off = set()
        self.root = self.server.password.parent

        async def forward(slot,action,body):
            self.calls.append((slot, action, body))
            if action=="status":
                return JSONResponse(self.agent)
            if action=="own-tools":
                if self.agent["engine"]!="genesis":
                    return JSONResponse({})
                self.off|={k for k,v in body.get("tools",{}).items() if not v}
                return JSONResponse(dict(engine="genesis",tools={k:k not in self.off for k in native_tools.ids("genesis")}))
            if "test" in body:
                return JSONResponse(dict(result="OK"))
            return JSONResponse(dict(fetch=body.get("fetch",False),search=False,has_key=False))

        app=self.server.app
        app.router.routes[:]=[r for r in app.router.routes if getattr(r,"path","")!="/api/access"]
        access_settings.install(app,self.root,{"0":"fake"},forward)
        added=app.router.routes[-2:]
        del app.router.routes[-2:]
        app.router.routes[:0]=added

    async def post(self,**kw):
        return await self.http.post("/api/access",headers=CSRF,json=dict(slot="0",**kw))

    async def test_owner_only(self):
        self.assertEqual((await self.post(fetch=True,search=False)).status_code,401)
        await self.login()
        self.assertEqual((await self.http.post("/api/0/web-settings",headers=CSRF,json={})).status_code,403)
        self.assertEqual((await self.post(fetch=True,search=1)).status_code,400)
        self.assertEqual((await self.post(fetch=True,search=False,admin=True)).status_code,400)
        self.assertEqual(self.calls,[])
        self.assertTrue((await self.post(fetch=True,search=False)).json()["fetch"])
        self.assertIn(("0","web-settings",{"fetch":True,"search":False}),self.calls)
        self.assertEqual((await self.post(test="fetch")).json(),{"result":"OK"})

    async def test_host_control_lifecycle(self):
        self.assertEqual(valid_controls("apply",{"exec":True},"openclaw"),False)
        self.assertFalse(valid_controls("apply",{"web_fetch":"false"},"openclaw"))
        self.assertFalse(valid_controls("apply",{"max_tokens":True},"openclaw"))
        self.assertFalse(valid_controls("apply",{"temperature":3},"openclaw"))
        await self.login()
        self.assertEqual((await self.post(action="read")).status_code,409)
        status=self.root/"engines-status.json"
        host=dict(seen=time.time(),can_control=True)
        status.write_text(json.dumps(host))
        self.agent["busy"]=True
        self.assertEqual((await self.post(action="apply",changes={"web_fetch":True})).status_code,409)
        self.assertTrue((await self.post(action="read")).json()["pending"])
        self.assertEqual((await self.post(action="read")).status_code,409)
        path=self.root/"engines.json"
        job=json.loads(path.read_text())
        self.assertTrue(valid_job(job,1,time.time()))
        self.assertFalse(valid_job(dict(job,controls="apply",changes={"shell":True}),1,time.time()))
        host.update(done=job["id"],native={"web_fetch":False})
        status.write_text(json.dumps(host))
        result=await self.http.get("/api/access?slot=0")
        self.assertEqual(result.json()["native"],host["native"])
        self.agent["busy"]=False
        self.assertTrue((await self.post(action="apply",changes={"web_fetch":True})).json()["pending"])
        self.assertEqual(json.loads(path.read_text())["changes"],{"web_fetch":True})

    async def test_tools_are_checked_against_the_engine(self):
        ok=lambda tools,engine: valid_controls("apply",{"tools":tools},engine)
        self.assertTrue(ok({"exec":True,"read":False},"openclaw"))
        self.assertTrue(ok({"terminal":True},"hermes"))
        for tools,engine in (({"exec":True},"hermes"),({"group:fs":True},"openclaw"),({"*":True},"openclaw"),
                             ({"exec":1},"openclaw"),({},"openclaw"),(["exec"],"openclaw"),({"exec":True},"other"),({"exec":True},None)):
            self.assertFalse(ok(tools,engine),(tools,engine))

    async def test_genesis_agents_need_no_helper(self):
        await self.login()
        self.agent.update(engine="genesis",gateway="")
        seen=(await self.http.get("/api/access?slot=0")).json()
        self.assertTrue(seen["online"])
        self.assertTrue(all(t["enabled"] for t in seen["native"]["catalog"]))
        self.assertEqual((await self.post(action="apply",changes={"tools":{"exec":True}})).status_code,400)
        self.assertEqual((await self.post(action="apply",changes={"temperature":1})).status_code,400)
        done=(await self.post(action="apply",changes={"tools":{"remember":False}})).json()
        self.assertEqual({t["id"] for t in done["native"]["catalog"] if not t["enabled"]},{"remember"})
        self.assertFalse((self.root/"engines.json").exists())
