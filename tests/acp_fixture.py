"""A small ACP agent for tests. It remembers, asks before acting, and can be told to hang."""
import json
import os
import sys

said, number = [], 100


def send(**data):
    sys.stdout.write(json.dumps(dict(jsonrpc="2.0", **data)) + "\n")
    sys.stdout.flush()


def update(**data):
    send(method="session/update", params=dict(sessionId="s1", update=data))


print("a stray line that is not JSON", flush=True)
for line in sys.stdin:
    m = json.loads(line)
    method, ident, p = m.get("method"), m.get("id"), m.get("params", {})
    if method == "initialize":
        send(id=ident, result=dict(protocolVersion=1, agentCapabilities=dict(loadSession=False, mcpCapabilities=dict(http=True))))
    elif method == "session/new":
        servers = p["mcpServers"]
        send(id=ident, result=dict(sessionId="s1"))
    elif method == "session/prompt":
        text = p["prompt"][0]["text"]
        said.append(text)
        if "HANG" in text:
            continue
        if "DELETE" in text:
            number += 1
            send(id=number, method="session/request_permission", params=dict(sessionId="s1", toolCall=dict(toolCallId="t1", title="Run rm -rf build", kind="execute", rawInput=dict(command="rm -rf build")),
                options=[dict(optionId="always", name="Always", kind="allow_always"), dict(optionId="yes", name="Yes", kind="allow_once"), dict(optionId="no", name="No", kind="reject_once")]))
            answer = json.loads(sys.stdin.readline())["result"]["outcome"]
            update(sessionUpdate="tool_call", toolCallId="t1", title="Run rm -rf build", status="pending")
            update(sessionUpdate="tool_call_update", toolCallId="t1", status="completed" if answer.get("optionId") == "yes" else "failed")
            reply = "Answer: " + str(answer.get("optionId"))
        elif "TOOLS" in text:
            reply = json.dumps(servers)
        else:
            reply = f"Message {len(said)} in {os.path.basename(os.getcwd())}. Told my role: {'You are a tester' in text}"
        for piece in (reply[:5], reply[5:]):
            update(sessionUpdate="agent_message_chunk", content=dict(type="text", text=piece))
        send(id=ident, result=dict(stopReason="end_turn"))
