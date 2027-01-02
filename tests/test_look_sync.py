import unittest

from test_boundary import CSRF, ServerCase

LOOK = dict(theme="light", hue=120, vivid=80, motion=None)


class Look(ServerCase):
    async def test_every_device_gets_the_same_look(self):
        self.assertEqual(401, (await self.http.get("/api/look")).status_code)
        await self.login()
        self.assertEqual({}, (await self.http.get("/api/look")).json())
        self.assertEqual(200, (await self.http.post("/api/look", json=LOOK, headers=CSRF)).status_code)
        self.assertEqual(LOOK, (await self.http.get("/api/look")).json())
        for bad in (dict(hue=361), dict(hue="1"), dict(hue=True), dict(vivid=-1), dict(theme="x"), dict(motion="full"), dict(more=1)):
            self.assertEqual(400, (await self.http.post("/api/look", json={**LOOK, **bad}, headers=CSRF)).status_code, bad)
        self.assertEqual(LOOK, (await self.http.get("/api/look")).json())


if __name__ == "__main__":
    unittest.main()
