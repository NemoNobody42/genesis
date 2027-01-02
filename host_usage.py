"""Reads this computer's CPU, memory, disks and GPU, and what each agent uses."""

import json
import os
import re
import shutil
import subprocess
import time

WINDOWS = os.name == "nt"
UNITS = {"b": 1, "kib": 2**10, "mib": 2**20, "gib": 2**30, "tib": 2**40,
         "kb": 10**3, "mb": 10**6, "gb": 10**9, "tb": 10**12}


def cpu_times():
    """Idle and total processor time so far."""
    if WINDOWS:
        import ctypes

        idle, kernel, user = (ctypes.c_ulonglong() for _ in range(3))
        ctypes.windll.kernel32.GetSystemTimes(
            ctypes.byref(idle), ctypes.byref(kernel), ctypes.byref(user)
        )
        return idle.value, kernel.value + user.value  # kernel time includes idle
    with open("/proc/stat") as f:
        values = [int(v) for v in f.readline().split()[1:9]]
    return values[3] + values[4], sum(values)


def memory():
    """Used and total bytes."""
    if WINDOWS:
        import ctypes

        class Status(ctypes.Structure):
            _fields_ = [("length", ctypes.c_ulong), ("load", ctypes.c_ulong)] + [
                (n, ctypes.c_ulonglong)
                for n in ("total", "free", "a", "b", "c", "d", "e")
            ]

        status = Status(length=ctypes.sizeof(Status))
        ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status))
        return status.total - status.free, status.total
    with open("/proc/meminfo") as f:
        info = {k: int(v.split()[0]) * 1024 for k, v in (r.split(":", 1) for r in f)}
    return info["MemTotal"] - info["MemAvailable"], info["MemTotal"]


def gpu(options):
    """The busiest NVIDIA card, or None."""
    if not shutil.which("nvidia-smi"):
        return None
    try:
        text = subprocess.run(
            ["nvidia-smi", "--query-gpu=utilization.gpu,memory.used,memory.total",
             "--format=csv,noheader,nounits"],
            capture_output=True, text=True, timeout=8, check=True, **options,
        ).stdout
        cards = [[int(v) for v in row.split(",")] for row in text.strip().splitlines()]
        load, used, total = max(cards, key=lambda c: c[1])
        return dict(percent=load, used=used * 2**20, total=total * 2**20)
    except (OSError, ValueError, subprocess.SubprocessError):
        return None


def drives():
    """Name and path of each fixed or plugged-in drive. Network drives are left out: one that is offline can hang."""
    if WINDOWS:
        import ctypes

        kernel, found = ctypes.windll.kernel32, []
        kernel.SetErrorMode(1)  # an empty card reader must not open a dialog
        for n in range(26):
            root = chr(65 + n) + ":\\"
            if kernel.GetLogicalDrives() >> n & 1 and kernel.GetDriveTypeW(root) in (2, 3):
                label = ctypes.create_unicode_buffer(261)
                kernel.GetVolumeInformationW(root, label, 261, None, None, None, None, 0)
                found.append((f"{root[:2]} {label.value}".strip(), root))
        return found
    with open("/proc/mounts", encoding="utf8", errors="replace") as f:
        return mounts(f.read())


def mounts(text):
    """Real disks from Linux's mount list, each once however often it is mounted."""
    found = {}
    for line in text.splitlines():
        device, path, kind = line.split()[:3]
        path = re.sub(r"\\([0-7]{3})", lambda m: chr(int(m[1], 8)), path)
        if kind == "zfs":
            device = device.split("/")[0]
        elif not device.startswith("/dev/") or device.startswith("/dev/loop") or kind in ("squashfs", "iso9660"):
            continue
        if path != "/boot" and not path.startswith("/boot/") and len(path) < len(found.get(device, path + "x")):
            found[device] = path
    return sorted((path, path) for path in found.values())


_disks = (0, [])


def disks():
    """Used and total space of every drive, read at most twice a minute so sleeping drives stay asleep longer."""
    global _disks
    if _disks[0] < time.monotonic() - 30 or not _disks[1]:
        found = []
        for name, path in drives():
            try:
                space = shutil.disk_usage(path)
            except OSError:
                continue  # an empty card reader or a locked drive
            if space.total:
                found.append(dict(name=name, used=space.used, total=space.total))
        _disks = (time.monotonic(), found[:16])
    return _disks[1]


def size(text):
    match = re.fullmatch(r"([\d.]+)([a-zA-Z]+)", text.strip())
    return int(float(match[1]) * UNITS[match[2].lower()]) if match else 0


def containers(text, services, cores):
    """Add an agent's engine to its worker. Everything else counts as Resonance."""
    from engines import CATALOG, LEGACY

    owner = {e: s for s, e in LEGACY.items()}
    agents, other = {}, dict(cpu=0.0, memory=0)
    for line in text.splitlines():
        try:
            row = json.loads(line)
            name = next(s for s in services if row["Name"].endswith(f"-{s}-1"))
            used = dict(
                cpu=float(row["CPUPerc"].rstrip("%")) / cores,
                memory=size(row["MemUsage"].split("/")[0]),
            )
        except (ValueError, KeyError, StopIteration):
            continue  # a stopped container reports "--"
        engine, _, slot = name.partition("-")
        if name[:3] == "bot" and name[3:].isdigit():
            slot = name[3:]
        elif engine in CATALOG:
            slot = slot or owner[engine]
        else:
            slot = None
        target = other if slot is None else agents.setdefault(slot, dict(cpu=0.0, memory=0))
        for key, value in used.items():
            target[key] += value
    for item in (*agents.values(), other):
        item["cpu"] = round(item["cpu"], 1)
    return agents, other


def sample(compose, folder, services, options):
    cores = os.cpu_count() or 1
    idle, total = cpu_times()
    started = time.monotonic()
    text = subprocess.run(
        [*compose, "stats", "--no-stream", "--format", "json"],
        cwd=folder, stdout=subprocess.PIPE, text=True, timeout=30, check=True, **options,
    ).stdout
    if time.monotonic() - started < 0.5:
        time.sleep(0.5)
    idle2, total2 = cpu_times()
    agents, other = containers(text, services, cores)
    used, full = memory()
    return dict(
        time=int(time.time()),
        system=dict(
            cpu=round(100 * (1 - (idle2 - idle) / max(1, total2 - total)), 1),
            cores=cores,
            memory=dict(used=used, total=full),
            disks=disks(),
            gpu=gpu(options),
        ),
        agents=agents,
        other=other,
    )
