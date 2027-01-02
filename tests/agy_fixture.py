#!/usr/bin/env python3
"""Stands in for Google's Antigravity program in tests: the same commands, no Google."""
import json
import os
import sys
from pathlib import Path

home = Path(os.environ["HOME"])
account, model, mode = home / "signed-in", "flash", "auto"
args = sys.argv[1:]


def send(**data):
    print(json.dumps(dict(jsonrpc="2.0", **data)), flush=True)


def update(**data):
    send(method="session/update", params=dict(sessionId="s", update=data))


def options():
    return [dict(id="mode", type="select", currentValue="default", options=[]), dict(id="model", name="Model", type="select", currentValue=model,
            options=[dict(group="g", name="Gemini", options=[dict(value="flash", name="Gemini Flash"), dict(value="pro", name="Gemini Pro")])])]


if args == ["logout"]:
    account.unlink(missing_ok=True)
    sys.exit()
if "--login" in args:
    print("Open this link in a browser to log in with Google:\r\n\r\n  https://accounts.google.com/o/oauth2/auth?client_id=test&state=abcdefghijk\r\n\r\nThen paste the code and press Enter:", flush=True)
    if input().strip() != "good-code":
        sys.exit("Wrong code")
    account.touch()
    sys.exit()
heard = []
for line in sys.stdin:
    m = json.loads(line)
    method, ident, p = m.get("method"), m.get("id"), m.get("params", {})
    if method == "initialize":
        send(id=ident, result=dict(protocolVersion=1, agentCapabilities=dict(loadSession=True, mcpCapabilities=dict(http=True))))
    elif method in ("session/new", "session/load", "session/prompt") and not account.exists():
        send(id=ident, error=dict(code=-32000, message="Authentication required"))
    elif method == "session/new":
        send(id=ident, result=dict(sessionId="s", configOptions=options()))
    elif method == "session/load":
        send(id=ident, result=dict(configOptions=options()))
    elif method == "session/set_mode":
        if (home / "no-modes").exists():
            send(id=ident, error=dict(code=-32601, message="Unknown"))
            continue
        mode = p["modeId"]
        send(id=ident, result={})
    elif method == "session/set_config_option":
        model = p["value"]
        send(id=ident, result=dict(configOptions=options()))
    elif method == "session/prompt":
        text = p["prompt"][0]["text"]
        heard.append(text)
        if "HANG" in text:
            continue
        reply = f"{model}: {mode}: {text if "WHOLE" in text else text[-60:]}"
        if "RUN" in text:
            send(id=900, method="session/request_permission", params=dict(sessionId="s", toolCall=dict(toolCallId="t", title="Run ls", kind="execute", rawInput=dict(command="ls -la")),
                 options=[dict(optionId="a", kind="allow_always"), dict(optionId="y", kind="allow_once"), dict(optionId="n", kind="reject_once")]))
            answer = json.loads(sys.stdin.readline())["result"]["outcome"].get("optionId")
            update(sessionUpdate="tool_call", toolCallId="t", title="Run ls", status="completed" if answer == "y" else "failed")
            reply = "Allowed" if answer == "y" else "Refused"
        update(sessionUpdate="agent_message_chunk", content=dict(type="text", text=reply))
        send(id=ident, result=dict(stopReason="end_turn"))
