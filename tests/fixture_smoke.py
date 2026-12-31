"""Run on a disposable test stack using tests/model_fixture.py."""

from smoke import post, time

assert post("0/probe") == ["qwen4"]


def finish():
    for _ in range(100):
        s = post("0/state")
        if not s["busy"]:
            return s["messages"][-1]["text"]
        time.sleep(0.25)
    raise AssertionError("Timeout")


post("0/chat", text="Remember the sky")
assert finish() == "Graph updated"
assert ["Sky", "color", "Blue"] in post("0/graph")
post(
    "0/chat",
    text="Image",
    image="data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII=",
)
assert finish() == "Vision received"
post("0/save", name="Skymaster", prompt="Test", task="Automated test", interval=1)
for _ in range(75):
    if post("0/state")["messages"][-1]["text"] == "Fixture reply":
        break
    time.sleep(1)
else:
    raise AssertionError("Scheduled job failed")
post("0/save", name="Skymaster", prompt="Test")
print("PASS model, vision, memory tool and real scheduler")
