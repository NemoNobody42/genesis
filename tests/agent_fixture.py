"""Fake Qwen provider with streaming for disposable gateway checks."""

import json, time
from fastapi import FastAPI
from fastapi.responses import StreamingResponse

app = FastAPI()


@app.get("/v1/models")
def models():
    return dict(data=[dict(id="qwen4", object="model", owned_by="local", max_model_len=65536, context_length=65536, context_window=65536)])


@app.get("/props")
def props():
    return {"default_generation_settings":{"n_ctx":65536}}

@app.post("/v1/chat/completions")
async def completion(body: dict):
    base = dict(id="chatcmpl-genesis", created=int(time.time()), model=body["model"])
    result = dict(role="assistant", content="Resonance integration confirmed.")
    if body.get("stream"):

        def chunks():
            for delta, reason in [(result, None), ({}, "stop")]:
                msg = dict(
                    **base,
                    object="chat.completion.chunk",
                    choices=[dict(index=0, delta=delta, finish_reason=reason)],
                )
                yield "data: " + json.dumps(msg) + "\n\n"
            yield "data: [DONE]\n\n"

        return StreamingResponse(chunks(), media_type="text/event-stream")
    return dict(
        **base,
        object="chat.completion",
        choices=[dict(index=0, message=result, finish_reason="stop")],
        usage=dict(prompt_tokens=30, completion_tokens=4, total_tokens=34),
    )
