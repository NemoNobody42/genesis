"""Notice when whoever asked has hung up, so that nobody works for an answer no one will read."""

import asyncio

_listening = set()  # a task without a reference can vanish


def watch(req):
    """An async function that tells whether the caller is gone. Call this after reading the body.

    Starlette's own is_disconnected gives up before the message arrives when the app has a
    middleware, as Resonance does. It then never says yes. So this waits for the message itself.
    """

    async def listen():
        while (await req.receive())["type"] != "http.disconnect":
            pass

    task = asyncio.create_task(listen())
    _listening.add(task)
    task.add_done_callback(_listening.discard)

    async def gone():
        return task.done()

    gone.stop = task.cancel
    return gone
