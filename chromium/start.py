"""Starts the browser and passes its control port on to the console. Chromium itself listens only inside this container."""

import asyncio
import socket
import sys

BROWSER = [
    "chromium-headless-shell",
    "--no-sandbox",  # its own sandbox needs rights this container was denied. The container is the sandbox
    "--disable-dev-shm-usage",
    "--disable-gpu",
    "--user-data-dir=/tmp/profile",
    "--remote-debugging-port=9222",
    # Everything goes through the console, which lets it out to public HTTPS sites only (see browser.py).
    # "<-loopback>" includes this container's own address, so a page cannot reach the control port.
    "--proxy-server=http://console:8899",
    "--proxy-bypass-list=<-loopback>",
    "--force-webrtc-ip-handling-policy=disable_non_proxied_udp",
    "--disable-background-networking",
    "--disable-component-update",
    "--disable-sync",
    "--no-first-run",
    "--no-pings",
    "--window-size=1280,800",
    "about:blank",
]


async def pipe(reader, writer):
    try:
        while block := await reader.read(65536):
            writer.write(block)
            await writer.drain()
    except OSError:
        pass
    finally:
        writer.close()


async def serve(reader, writer):
    try:
        console = {f[4][0] for f in await asyncio.get_running_loop().getaddrinfo("console", None, type=socket.SOCK_STREAM)}
        if writer.get_extra_info("peername")[0] not in console:
            raise OSError
        there = await asyncio.open_connection("127.0.0.1", 9222)
    except OSError:
        return writer.close()
    await asyncio.gather(pipe(reader, there[1]), pipe(there[0], writer))


async def main():
    chrome = await asyncio.create_subprocess_exec(*BROWSER, stderr=asyncio.subprocess.DEVNULL)
    await asyncio.start_server(serve, "0.0.0.0", 9223)
    sys.exit(await chrome.wait() or 1)  # Docker starts it again


asyncio.run(main())
