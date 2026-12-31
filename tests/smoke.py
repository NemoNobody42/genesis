"""Run only on a disposable installation with at least two slots."""

import httpx, pathlib, time

c = httpx.Client(
    base_url="http://127.0.0.1:18787/api/", headers={"x-genesis": "1"}, trust_env=False
)


def post(path, **kwargs):
    r = c.post(path, json=kwargs)
    assert r.is_success, (path, r.status_code, r.text[:100])
    return r.json()


assert c.get("bots").status_code == 401
post("login", password=pathlib.Path(".password").read_text().strip())
print(c.get("bots").json())
for i, name in enumerate(["Skymaster", "Webmaster"]):
    post(str(i) + "/save", name=name, prompt="Test assistant")
post("0/graph", a='Cloud "A"', b="above", c="Garden")
assert ['Cloud "A"', "above", "Garden"] in post("0/graph")
assert not post("1/graph")
post("1/pause")
assert c.post("1/chat", json={"text": "test"}).status_code == 409
assert post("0/state")["active"]
post("1/resume")
print("PASS")
