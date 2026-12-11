"""Unprivileged agent-browser CLI server inside the per-account namespaces."""

import asyncio
import base64
import hashlib
import json
import os
import re
import struct
import socket
import sys
import tempfile
from pathlib import Path

RUNTIME = Path("/opt/potato-hermes-lite/current/browser")
CLI = RUNTIME / "bin/agent-browser"
CHROME = RUNTIME / "chrome/chrome-linux64/chrome"


def check_arguments(args):
    # Only expose the local CLI operations used by Hermes. Connection and
    # browser launch options are owned by this service.
    if not isinstance(args, list) or not all(isinstance(arg, str) for arg in args):
        raise ValueError
    i = 0
    while i < len(args):
        if args[i : i + 2] == ["--engine", "chrome"]:
            i += 2
        elif args[i] == "--json":
            i += 1
        elif (
            args[i] == "--session"
            and i + 1 < len(args)
            and re.fullmatch(r"[a-zA-Z0-9_.-]{1,64}", args[i + 1])
        ):
            i += 2
        else:
            break
    commands = {
        "open",
        "snapshot",
        "click",
        "fill",
        "scroll",
        "back",
        "press",
        "console",
        "errors",
        "eval",
        "record",
        "close",
        "screenshot",
        "dialog",
    }
    options = {"-c", "--clear", "--full", "--annotate"}
    if i == len(args) or args[i] not in commands:
        raise ValueError
    if any(arg.startswith("-") and arg not in options for arg in args[i + 1 :]):
        raise ValueError
    return args[i]


async def run_cli(reader, args, env, cwd, out, err):
    proc = await asyncio.create_subprocess_exec(
        CLI, *args, env=env, cwd=cwd,
        stdin=asyncio.subprocess.DEVNULL, stdout=out, stderr=err,
    )
    exited = asyncio.create_task(proc.wait())
    closed = asyncio.create_task(reader.read(1))
    try:
        done, _ = await asyncio.wait([exited, closed], return_when=asyncio.FIRST_COMPLETED)
        return None if closed in done else proc.returncode
    finally:
        closed.cancel()
        if proc.returncode is None:
            proc.kill()
        await exited


def network_changed(out):
    try:
        reply = json.loads(os.pread(out.fileno(), 4096, 0))
    except (ValueError, UnicodeError):
        return False
    return isinstance(reply, dict) and reply.get("success") is False and (
        reply.get("error") == "Navigation failed: net::ERR_NETWORK_CHANGED"
    )


async def serve_command(reader, writer):

    async def send(channel, value):
        writer.write(json.dumps([channel, value]).encode() + b"\n")
        await writer.drain()

    try:
        peer = writer.get_extra_info("socket").getsockopt(
            socket.SOL_SOCKET, socket.SO_PEERCRED, 12
        )
        if struct.unpack("3i", peer)[1] != os.geteuid():
            raise ValueError
        request = json.loads(await asyncio.wait_for(reader.readline(), 10))
        args = request["args"]
        command = check_arguments(args)
        # Keep sessions from independent TUI tasks separate inside private /tmp.
        name = hashlib.sha256(request["session_dir"].encode()).hexdigest()[:24]
        socket_dir = Path("/tmp") / name
        socket_dir.mkdir(mode=0o700, exist_ok=True)
        env = dict(
            os.environ,
            AGENT_BROWSER_CONFIG="/usr/local/libexec/potato-web/browser.json",
            AGENT_BROWSER_ENGINE="chrome",
            AGENT_BROWSER_EXECUTABLE_PATH=str(CHROME),
            AGENT_BROWSER_SOCKET_DIR=str(socket_dir),
            AGENT_BROWSER_IDLE_TIMEOUT_MS="300000",
            AGENT_BROWSER_ARGS="--disable-dev-shm-usage",
        )
        # Native daemon children can keep stdout/stderr open after the CLI exits.
        with tempfile.TemporaryFile() as out, tempfile.TemporaryFile() as err:
            status = await run_cli(reader, args, env, request["cwd"], out, err)
            # Chromium may report a network change on the first navigation as
            # the sandbox interface comes up. Retry just that navigation once.
            if status is not None and command == "open" and network_changed(out):
                for stream in (out, err):
                    stream.seek(0)
                    stream.truncate()
                status = await run_cli(reader, args, env, request["cwd"], out, err)
            if status is None:
                return
            for channel, stream in (("out", out), ("err", err)):
                stream.seek(0)
                while chunk := stream.read(32768):
                    await send(channel, base64.b64encode(chunk).decode())
            await send("exit", status)
    except (ValueError, OSError, KeyError, TypeError, TimeoutError):
        if not writer.is_closing():
            try:
                await send(
                    "err",
                    base64.b64encode(b"Private browser request failed\n").decode(),
                )
                await send("exit", 1)
            except OSError:
                pass
    finally:
        writer.close()


async def main():
    os.umask(0o077)
    if os.getuid() == 0:
        sys.exit("Browser worker requires an unprivileged account")
    for _ in range(200):
        if any(name == "tap0" for _, name in socket.if_nameindex()):
            break
        await asyncio.sleep(0.05)
    else:
        sys.exit("Private browser network unavailable")
    server = await asyncio.start_unix_server(
        serve_command, sock=socket.socket(fileno=0), limit=2 * 1024 * 1024
    )
    async with server:
        await server.serve_forever()


if __name__ == "__main__":
    asyncio.run(main())
