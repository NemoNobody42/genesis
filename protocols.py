"""Agent-authored procedures. Never interpret model output as executable code."""
from datetime import datetime
from zoneinfo import ZoneInfo
from apscheduler.triggers.cron import CronTrigger
from pydantic import BaseModel, ConfigDict, Field
import secrets
import time
import re

class Procedure(BaseModel):
    model_config=ConfigDict(extra="forbid", str_strip_whitespace=True)
    name:str=Field(min_length=1,max_length=80)
    steps:list[str]=Field(min_length=1,max_length=16)
    cron:str=Field(default="",max_length=100)
    interval:int=Field(default=0,ge=0,le=525600,strict=True)

    def build(self,timezone):
        if self.cron and self.interval or any(not s.strip() or len(s)>1500 for s in self.steps):
            raise ValueError
        if sum(map(len,self.steps))>8000:
            raise ValueError
        record=self.model_dump()
        record.update(id=secrets.token_hex(10),enabled=True,timezone=timezone,last=None)
        record["next"]=next_time(record)
        return record


CLOCK=r"^(([01]\d|2[0-3]):[0-5]\d)?$"  # a 24-hour time, or empty


def next_repeat(c):
    """When an agent's recurring task runs next: at its time of day, or after its interval."""
    if c.get("at"):
        hour,minute=c["at"].split(":")
        return next_time(dict(interval=0,cron=f"{int(minute)} {int(hour)} * * *",timezone=c.get("timezone","UTC")))
    return int(time.time())+60*c["interval"]


def next_time(p):
    if p["interval"]:
        return int(time.time())+60*p["interval"]
    if not p["cron"]:
        return None
    parts=p["cron"].split()
    if len(parts)!=5 or not re.fullmatch(r"[a-zA-Z0-9*, /-]+",p["cron"]):
        raise ValueError
    # Named weekdays avoid the Sunday/Monday numbering difference in cron implementations.
    if any(c.isdigit() for c in parts[4]):
        raise ValueError("Use weekday names such as mon-fri")
    zone=ZoneInfo(p["timezone"])
    trigger=CronTrigger.from_crontab(p["cron"],timezone=zone)
    fire=trigger.get_next_fire_time(None,datetime.now(zone))
    if not fire:
        raise ValueError
    return int(fire.timestamp())


def describe(p):
    return "Protocol: "+p["name"]+"\n"+"\n".join(f"{i}. {step}" for i,step in enumerate(p["steps"],1))


def permitted_actions(approved):
    draft={"name":"draft_instructions","description":"Propose replacement standing instructions for the owner to review. Use only for an explicit discussion of your ongoing role. You cannot approve them.","parameters":{"type":"object","properties":{"instructions":{"type":"string"}},"required":["instructions"]}}
    tools=[{"type":"function","function":draft}]
    if approved:
        tools.append({"type":"function","function":{"name":"create_protocol","description":"Save an ordered procedure. For a recurring job set interval in minutes OR five-field cron using weekday names, e.g. 0 9 * * mon-fri. Omit both for manual use. Do not duplicate existing procedures.","parameters":Procedure.model_json_schema()}})
        tools.append({"type":"function","function":{"name":"run_protocol","description":"Load the steps of an enabled protocol by name and perform them now using your approved tools. Report the result.","parameters":{"type":"object","properties":{"name":{"type":"string"}},"required":["name"]}}})
    return tools
