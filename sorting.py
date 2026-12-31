"""Sorts what a service offers into groups a person recognises.

Only the order and wording of the list depend on this. It never decides what an
agent may use, and nothing is chosen without the owner. `detail` marks technical
items that are folded away. `suggest` marks harmless ones that most people want.
"""

import re

# Home Assistant: what a thing is for, by its kind or by what it measures.
PURPOSE = {
    "Lights and switches": {"light", "switch", "fan", "humidifier"},
    "Climate": {"climate", "water_heater", "temperature", "humidity", "carbon_dioxide", "pm25", "aqi"},
    "Doors, motion and security": {"lock", "cover", "camera", "alarm_control_panel", "valve", "siren", "door", "window", "motion",
                                   "occupancy", "presence", "garage_door", "opening", "smoke", "moisture", "gas", "carbon_monoxide", "vibration"},
    "Energy": {"energy", "power"},
    "Media": {"media_player", "remote"},
    "People and places": {"person", "device_tracker", "zone"},
    "Weather and sun": {"weather", "sun"},
    "Lists and calendar": {"todo", "calendar"},
    "Routines": {"automation", "script", "scene", "timer", "schedule", "counter", "input_boolean", "input_number", "input_select",
                 "input_text", "input_datetime", "input_button"},
    "Robots": {"vacuum", "lawn_mower"},
}
FOR = {kind: title for title, kinds in PURPOSE.items() for kind in kinds}
# Apps people think of by name, so everything from one stays together.
APPS = {
    "jellyfin": "Jellyfin", "plex": "Plex", "emby": "Emby", "kodi": "Kodi", "spotify": "Spotify", "sonarr": "Sonarr", "radarr": "Radarr",
    "nextcloud": "Nextcloud", "pi_hole": "Pi-hole", "adguard": "AdGuard Home", "uptime_kuma": "Website and server checks",
    "uptimerobot": "Website and server checks", "backup": "Home Assistant backups", "synology_dsm": "Synology NAS", "qnap": "QNAP NAS",
    "proxmoxve": "Proxmox", "portainer": "Portainer", "unifi": "UniFi network", "truenas": "TrueNAS", "glances": "Computer health",
    "systemmonitor": "Computer health", "transmission": "Transmission", "qbittorrent": "qBittorrent", "mobile_app": "Phones",
    "speedtestdotnet": "Internet speed", "github": "GitHub", "octoprint": "OctoPrint", "immich": "Immich", "hassio": "Home Assistant system",
}
OTHER = "Other"
# Kinds that hold settings or plumbing, not something to ask about.
PLUMBING = {"update", "conversation", "tts", "stt", "event", "zone", "button", "number", "select", "text", "image", "wake_word",
            "ai_task", "notify", "date", "time", "datetime", "input_button", "remote", "tag"}
TECHNICAL = re.compile(
    r"\b(version|php|web ?server|debug|theme|enabled|cached|forwarded|swap|cache|firmware|uptime|"
    r"monitor(ed)? (type|url|hostname|port)|manager state|(mail|group|link|room|user|passwordless link)s? shares|"
    r"shares (sent|received)|storages.*|last (5|15) minutes|last hour|response time|domains blocked|unique \w+|"
    r"limit|maximum|signal strength|rssi|lqi|mac address|ip address|ssid|bssid|last attempted.*|"
    r"backup size|next (noon|midnight|dawn|dusk)|total memory|audio output|storage)\b", re.I)
# In a long group only the headline figures stay in view.
HEADLINE = re.compile(r"\b(status|state|free|used|battery|available|temperature|humidity|percentage|blocked|active|apps installed|"
                      r"files|cpu load|queries|expiry|last successful|download|upload|ping|now playing)\b", re.I)


def home(states, apps=None):
    """Home Assistant's states, with the app each one comes from when that is known."""
    apps, groups = apps or {}, {}
    for e in states:
        key, at = e["entity_id"], e.get("attributes") or {}
        kind, app = key.split(".")[0], apps.get(key, "")
        name = str(at.get("friendly_name") or key)[:80]
        measures = at.get("device_class") if kind in ("sensor", "binary_sensor") else ""
        if app in APPS:
            title = APPS[app]
        elif app == "sun":
            title = "Weather and sun"
        elif kind in FOR or measures in FOR:
            title = FOR.get(kind) or FOR[measures]
        elif app and kind not in PLUMBING:
            title = app.replace("_", " ").capitalize()
        else:
            title = OTHER
        detail = kind in PLUMBING or bool(TECHNICAL.search(name))
        groups.setdefault(title, []).append(
            dict(id=key, name=name, now=now(e.get("state"), at) if kind != "person" else "", detail=detail,
                 # Where people are, and anything that can be switched, is for the owner to pick.
                 suggest=not detail and e.get("state") not in ("unavailable", "unknown") and kind not in ("person", "device_tracker", "camera", "light", "switch", "lock", "cover",
                                                     "alarm_control_panel", "script", "scene", "automation", "siren", "valve")))
    out = []
    for title, items in groups.items():
        # One leftover reading is not worth a group of its own.
        if len(items) < 2 and title not in PURPOSE and title not in APPS.values():
            title = OTHER
        if sum(not i["detail"] for i in items) > 8 and title not in PURPOSE:
            for i in items:
                if not HEADLINE.search(i["name"]) and i["id"].startswith(("sensor.", "binary_sensor.")):
                    i["detail"], i["suggest"] = True, False
        for i in items:
            # "Nextcloud Free space" inside Nextcloud is just "Free space".
            short = i["name"][len(title):].strip(" -:") if i["name"].lower().startswith(title.lower() + " ") else ""
            i["short"] = short[:1].upper() + short[1:] if short else i["name"]
            i["group"] = title
        out += items
    order = [*PURPOSE, *sorted({i["group"] for i in out} - {*PURPOSE, OTHER}, key=str.lower), OTHER]
    return sorted(out, key=lambda i: (order.index(i["group"]), i["detail"]))


def now(state, attributes):
    """The current reading in a few characters, or nothing when it would not help."""
    state = str(state)
    if state in ("unavailable", "unknown", "None", ""):
        return "No reading now"
    if attributes.get("device_class") == "timestamp" or re.match(r"\d{4}-\d\d-\d\dT", state):
        return state[:40]  # the page shows it in the owner's time
    try:
        number = float(state)
        state = f"{number:,.0f}" if abs(number) >= 100 or number == int(number) else f"{number:.1f}" if abs(number) >= 1 else f"{number:.2f}"
    except (ValueError, OverflowError):
        state = state.replace("_", " ")[:40]
        return state[:1].upper() + state[1:]
    unit = str(attributes.get("unit_of_measurement") or "")[:12]
    return f"{state}{'' if unit.startswith(('%', '°')) else ' '}{unit}".strip()


READ, CHANGE, REMOVE, UNSURE = "Look things up", "Create and change", "Delete and remove", "Other tools"
READS = set("get list search read find fetch query show describe view check lookup browse count retrieve status info inspect explain summarize compare download resolve".split())
REMOVES = set("delete remove destroy drop purge erase wipe clear uninstall revoke terminate truncate reset".split())
CHANGES = set("create add update set write edit send post upload move rename insert save put patch turn start stop run execute play pause enable disable toggle "
              "assign merge push publish reply share copy import install schedule cancel close open approve submit apply make generate broadcast comment fork invite".split())


def tools(offered):
    """An MCP server's tools, by what they do. Its own hints can only make a tool more careful, or settle an unclear name."""
    out = []
    for name, description, *hints in offered:
        hint = hints[0] if hints else {}
        words = re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", name).lower().replace("-", " ").replace("_", " ").split()
        verb = next((w for w in words if w in READS | REMOVES | CHANGES), "")
        if verb in REMOVES or (verb not in READS and hint.get("destroys")):
            group = REMOVE
        elif verb in CHANGES or hint.get("reads") is False:
            group = CHANGE
        elif verb in READS or hint.get("reads"):
            group = READ
        else:
            group = UNSURE
        text = re.split(r"(?<=[.!?])\s|\n", description.strip(), maxsplit=1)[0][:160]
        title = " ".join(words)
        out.append(dict(id=name, name=text, short=title[:1].upper() + title[1:], now="" if text == name else text,
                        group=group, detail=False, suggest=group == READ))
    order = [READ, CHANGE, REMOVE, UNSURE]
    return sorted(out, key=lambda i: order.index(i["group"]))
