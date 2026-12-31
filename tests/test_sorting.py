"""The sorted list only helps the owner choose. It must be right about what is risky."""

import collections
import pathlib
import re
import unittest

import sorting


def entity(key, name, state="1", **attributes):
    return dict(entity_id=key, state=state, attributes=dict(friendly_name=name, **attributes))


class Sorting(unittest.TestCase):
    def home(self, states, apps=None):
        return {i["id"]: i for i in sorting.home(states, apps)}

    def test_home_groups_by_purpose_and_app(self):
        cloud = ["Free space", "PHP version", "Amount of files", "Amount of room shares"]
        states = [entity(f"sensor.c{n}", "Nextcloud " + x) for n, x in enumerate(cloud)] + [
            entity("media_player.phone", "Pixel", "idle"), entity("media_player.tv", "TV", "off"), entity("light.desk", "Desk", "on"),
            entity("person.sam", "Sam", "home"), entity("sensor.hall", "Hall", "20.5", device_class="temperature", unit_of_measurement="°C"),
            entity("update.core", "Core", "on"), entity("sensor.sun_next_noon", "Sun Next noon", "2026-12-31T17:17:30+00:00", device_class="timestamp")]
        got = self.home(states, {**{f"sensor.c{n}": "nextcloud" for n in range(4)}, "media_player.phone": "jellyfin", "sensor.sun_next_noon": "sun"})
        self.assertEqual(len(got), len(states))
        self.assertEqual([got[f"sensor.c{n}"]["detail"] for n in range(4)], [False, True, False, True])
        self.assertEqual((got["sensor.c0"]["group"], got["sensor.c0"]["short"]), ("Nextcloud", "Free space"))
        self.assertEqual(got["media_player.phone"]["group"], "Jellyfin")
        self.assertEqual(got["media_player.tv"]["group"], "Media")
        self.assertEqual((got["sensor.hall"]["group"], got["sensor.hall"]["now"]), ("Climate", "20.5°C"))
        self.assertEqual((got["update.core"]["group"], got["update.core"]["detail"]), ("Other", True))
        self.assertEqual(got["sensor.sun_next_noon"]["now"][:10], "2026-12-31")
        # Never offered as a shortcut: where people are, and what can be switched.
        self.assertEqual((got["person.sam"]["now"], got["person.sam"]["suggest"], got["light.desk"]["suggest"]), ("", False, False))

    def test_home_without_app_names(self):
        got = self.home([entity("sensor.a", "Nextcloud Files"), dict(entity_id="weather.home", state="sunny")])
        self.assertEqual((got["sensor.a"]["group"], got["weather.home"]["group"]), ("Other", "Weather and sun"))

    def test_tools_by_what_they_do(self):
        def group(name, **hint):
            return sorting.tools([(name, "Does it. More text.", hint)])[0]["group"]
        for name in ("list_issues", "getUser", "repo-search", "HassGetState"):
            self.assertEqual(group(name), sorting.READ, name)
        for name in ("create_issue", "HassTurnOn", "send_mail"):
            self.assertEqual(group(name), sorting.CHANGE, name)
        for name in ("delete_file", "removeUser", "repo_purge"):
            self.assertEqual(group(name), sorting.REMOVE, name)
        self.assertEqual(group("frobnicate"), sorting.UNSURE)
        self.assertEqual(group("frobnicate", reads=True), sorting.READ)
        self.assertEqual(group("frobnicate", destroys=True), sorting.REMOVE)
        # A server cannot pass off a risky name as harmless.
        self.assertEqual(group("delete_file", reads=True), sorting.REMOVE)
        self.assertEqual(group("send_mail", reads=True), sorting.CHANGE)
        self.assertEqual(group("get_and_wipe", reads=False), sorting.CHANGE)
        (tool,) = sorting.tools([("send_mail", "Sends it. More.")])
        self.assertEqual((tool["short"], tool["now"], tool["suggest"]), ("Send mail", "Sends it.", False))

    def test_page_scripts_share_no_names(self):
        root = pathlib.Path(sorting.__file__).parent
        names = collections.Counter()
        for name in re.findall(r'src="/(static/\w+\.js)"', (root / "static/index.html").read_text(encoding="utf8")):
            names.update(re.findall(r"^(?:const|let|var|class|function|async function) (\w+)", (root / name).read_text(encoding="utf8"), re.M))
        self.assertGreater(len(names), 100)
        self.assertEqual([n for n, times in names.items() if times > 1], [])


if __name__ == "__main__":
    unittest.main()
