"""Owner decisions, standing instructions and bounded per-agent automation."""
import time,secrets,json
from fastapi import HTTPException
from firewall import Refused
from protocols import Procedure,next_repeat,next_time,describe

LIFE=86400  # a request waits a day, like messages between agents

class Agency:
    def __init__(self,get,put,log,message):
        self.get,self.put,self.log,self.message=get,put,log,message

    def pending(self):
        original=self.get("pending",[])
        items=[p for p in original if p["expires"]>time.time()]
        if len(items)!=len(original):
            self.put("pending",items)
            self.log("Pending connector approval expired")
        return items

    def draft(self,text):
        if not isinstance(text,str) or not 1<=len(text.strip())<=12000:
            raise ValueError
        self.put("draft",dict(id=secrets.token_hex(12),instructions=text.strip()))
        self.log("Instructions ready for review")
        return "Standing instructions drafted. Waiting for owner approval."

    def queue(self,key):
        """Approved while the agent works. It is carried out as soon as that work ends."""
        now=int(time.time())
        draft=self.get("draft")
        if draft and draft["id"]==key:
            self.put("draft",{**draft,"ok":now})
            self.log("Instructions approved. They apply after the current task")
            return
        items=self.pending()
        item=next((p for p in items if p["id"]==key),None)
        if item is None:
            raise HTTPException(409,"This request is no longer pending")
        if not item.get("ok"):
            item.update(ok=now,expires=now+3600)
            self.put("pending",items)
            self.log("Approved once: "+item["tool"]+". It runs after the current task")

    def unqueue(self):
        """Stop means stop: what was lined up needs the owner's word again."""
        draft,items=self.get("draft"),self.pending()
        waiting=bool(self.get("runs"))
        if draft and draft.pop("ok",None):
            self.put("draft",draft)
            waiting=True
        for p in items:
            waiting|=bool(p.pop("ok",None))
        if waiting:
            self.put("pending",items)
            self.put("runs",[])
            self.log("Queued work was stopped too. Approve it again if you still want it")

    def decide(self,body):
        key=body.get("id")
        draft=self.get("draft")
        if draft and draft["id"]==key:
            cfg=self.get("config")
            if body.get("approve") is True:
                cfg["prompt"]=draft["instructions"]
                self.put("config",cfg)
                self.put("approved",True)
                self.put("pending",[])
                self.put("thread",None)
                self.put("hermes_id",None)
                self.put("next",next_repeat(cfg))
                self.log("Standing instructions approved")
                self.message("assistant","Instructions approved. I can now create and run protocols within the permissions you configured.")
            else:
                self.log("Instruction draft discarded")
            self.put("draft",None)
            return
        items=self.pending()
        item=next((p for p in items if p["id"]==key),None)
        if item is None:
            raise HTTPException(409,"This request is no longer pending")
        # Consume before dispatch. Never replay an uncertain external action.
        self.put("pending",[x for x in items if x!=item])
        if body.get("approve") is True:
            self.log("Approved once: "+item["tool"])
            return item
        self.log("Denied: "+item["tool"])
        self.message("assistant","The request for "+item["tool"]+" was denied. No action taken.")

    def hold(self,index,c,tool,args,why=""):
        if not isinstance(args,dict) or len(json.dumps(args))>12000:
            raise ValueError
        if c["kind"]=="ha" and (args.get("entity") not in c["allow"] or
            (args.get("action")!="state" and not (c["write"] and args.get("action") in ("turn_on","turn_off") and args["entity"].split(".")[0] in ("light","switch")))):
            raise PermissionError
        items=self.pending()
        if not any(p["index"]==index and p["args"]==args and p["tool"]==tool for p in items):
            if len(items)>=20:
                raise Refused("Twenty requests already wait for the owner. Finish without this one.")
            items.append(dict(id=secrets.token_hex(12),expires=int(time.time())+LIFE,why=why,index=index,kind=c["kind"],name=c.get("name",""),
                url=c["url"],method=c["method"] if c["kind"]=="api" else "",tool=tool,args=args))
            self.put("pending",items)
        self.log("Approval required: "+tool)
        return "Waiting for your approval to use "+tool+". The action has not run."

    def create(self,args):
        if not self.get("approved"):
            raise PermissionError
        items=self.get("jobs",[])
        proc=Procedure(**args).build(self.get("config").get("timezone","UTC"))
        if len(items)>=32 or any(p["name"].casefold()==proc["name"].casefold() for p in items):
            raise ValueError
        self.put("jobs",items+[proc])
        self.log("Protocol created: "+proc["name"])
        return json.dumps(proc)

    def job(self,key,action):
        items=self.get("jobs",[])
        p=next((p for p in items if p["id"]==key),None)
        if not p:
            raise HTTPException(404,"Unknown protocol")
        if action=="delete":
            items.remove(p)
        elif action=="toggle":
            p["enabled"]=not p["enabled"]
            p["next"]=next_time(p) if p["enabled"] else None
        elif action=="run" and p["enabled"] and self.get("approved"):
            p["last"]=int(time.time())
            p["next"]=next_time(p)
        else:
            raise HTTPException(409,"Protocol disabled or instructions not approved")
        self.put("jobs",items)
        self.log("Protocol "+action+": "+p["name"])
        return describe(p)

    def context(self,interactive):
        if not interactive:
            return "\nPerform only the requested task. Do not create new jobs or change your instructions."
        jobs=[p["name"] for p in self.get("jobs",[]) if p["enabled"]]
        return ("\nChat normally. Ask clarifying questions about unclear long-term responsibilities. "
          "When the owner asks you to establish or change standing instructions, use draft_instructions with the complete proposed role and wait for approval. "
          "Never claim that you created a job or performed an action without a successful tool result. "
          + ("When asked, use create_protocol for repeatable procedures and cron jobs. Existing protocols: "+json.dumps(jobs)
             if self.get("approved") else "Standing instructions have not been approved. Discuss requested recurring work and draft instructions before establishing protocols.")
          +" Time zone: "+self.get("config").get("timezone","UTC"))

