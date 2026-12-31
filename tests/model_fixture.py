"""Deterministic local test double. No model weights or network API."""

from fastapi import FastAPI

app = FastAPI()


@app.get("/v1/models")
def models():
    return {"data": [{"id": "qwen4"}]}


@app.post("/v1/chat/completions")
def chat(body: dict):
    msg = body["messages"][-1]
    reply = {"role": "assistant", "content": "Fixture reply"}
    if isinstance(msg["content"], list):
        assert not body.get("tools")
        reply["content"] = "Vision received"
    elif msg["role"] == "user" and msg["content"] == "Remember the sky":
        reply.update(
            content=None,
            tool_calls=[
                dict(
                    id="123",
                    type="function",
                    function=dict(
                        name="remember",
                        arguments='{"subject":"Sky","relationship":"color","object":"Blue"}',
                    ),
                )
            ],
        )
    elif msg["role"] == "tool":
        reply["content"] = "Graph updated"
    return dict(choices=[dict(message=reply)])
