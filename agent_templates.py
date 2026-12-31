"""Saved agent roles are independent of deployment credentials and live agents."""
import json
import secrets
from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from typing import Literal
from engines import CATALOG
from protocols import CLOCK

class Template(BaseModel):
    model_config=ConfigDict(extra="forbid",str_strip_whitespace=True)
    name:str=Field(min_length=1,max_length=48)
    description:str=Field(default="",max_length=240)
    prompt:str=Field(min_length=1,max_length=12000)
    engine:Literal[("genesis",*CATALOG)]="genesis"
    interval:int=Field(default=0,ge=0,le=525600,strict=True)
    at:str=Field(default="",pattern=CLOCK)
    task:str=Field(default="",max_length=4000)

STARTERS=[
 ("assistant","Personal assistant","Organize information and turn requests into practical next steps.",
 "Help me plan and complete everyday tasks. Keep replies concise, flag assumptions and ask for clarification when an important detail is missing. Use available tools only when needed and verify the outcome before reporting success."),
 ("research","Research analyst","Compare sources, check claims and identify gaps in the evidence.",
 "Answer research questions using the materials and tools available to you. Compare important claims, identify disagreements and distinguish evidence from inference. Cite only sources you have actually reviewed. Flag questions you cannot verify."),
 ("writing","Writing partner","Draft, revise and adapt text for different audiences.",
 "Help draft and revise writing for its intended reader. Preserve the author's meaning and voice. Prefer clear, specific language. Return a polished draft and flag factual claims that need checking."),
 ("data","Data analyst","Explore tables, identify trends and summarize findings.",
 "Analyze the supplied data. Check units, date ranges, missing values and outliers before drawing conclusions. Give a concise summary and show how key numbers were derived. State when a file is incomplete or truncated."),
 ("operations","Operations monitor","Review connected services and report changes that need attention.",
 "Review only the services I connect. Summarize current status, significant changes and unresolved issues. Use read-only checks. If a check fails, identify what could not be verified. Do not make changes."),
 ("documents","Document reviewer","Review documents, images and video frames for important details.",
 "Examine the supplied material and summarize its purpose, important details and open questions. Use page numbers or timestamps when available. Distinguish what is visible from interpretation. Flag missing or unclear content.")
]

class Library:
    def __init__(self,path):
        self.path=path
        self.builtins=[dict(id=k,builtin=True,**Template(name=n,description=d,prompt=p).model_dump()) for k,n,d,p in STARTERS]
        self.saved=json.loads(path.read_text()) if path.exists() else []

    def list(self):
        return self.builtins+self.saved

    def update(self,body):
        key=body.get("id")
        existing=next((t for t in self.saved if t["id"]==key),None)
        if key and not existing:
            raise HTTPException(404,"Choose a saved template to edit. Duplicate a starter to customize it.")
        updated=self.saved.copy()
        if body.get("action")=="delete" and existing:
            updated.remove(existing)
        elif body.get("action")=="save":
            try:
                item=Template.model_validate(body.get("template")).model_dump()
            except ValidationError:
                raise HTTPException(400,"Check the template name, instructions and schedule. Connection settings cannot be stored in templates.")
            if item["at"] and item["interval"]!=1440:
                raise HTTPException(400,"A time of day needs a daily schedule.")
            if item["interval"] and not item["task"]:
                raise HTTPException(400,"Add a recurring task or set the interval to zero.")
            if any(t["name"].casefold()==item["name"].casefold() and t["id"]!=key for t in self.list()):
                raise HTTPException(409,"Choose a different template name.")
            item.update(id=key or secrets.token_hex(12),builtin=False)
            if existing:
                updated[updated.index(existing)]=item
            else:
                updated.append(item)
        else:
            raise HTTPException(400,"Invalid template operation")
        tmp=self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(updated))
        tmp.chmod(0o600)
        tmp.replace(self.path)
        self.saved=updated
        return self.list()
