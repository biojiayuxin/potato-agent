"""Run with the installed Lite Python as a confined, opt-in web test account."""

import argparse
import json
import os
import re
import subprocess
import tempfile
import uuid
from pathlib import Path

from PIL import Image
from potato_hermes_lite.browser_images import browser_image
from tools import browser_tool as browser


def check(url=None):
    for path in ("/", "/proc", "/sys/kernel/debug"):
        try:
            os.listdir(path)
        except PermissionError:
            continue
        raise AssertionError(f"Canary could enumerate {path}")

    home = Path.home()
    key = "web-sandbox-" + uuid.uuid4().hex
    with tempfile.TemporaryDirectory(dir=home) as tmp:
        directory = Path(tmp)
        page = directory / "index.html"
        page.write_text("<title>Potato browser canary</title>", encoding="utf-8")

        def command(name, *args):
            result = browser._run_browser_command(
                key, name, list(args), _engine_override="chrome"
            )
            if not result.get("success"):
                raise RuntimeError(f"Browser canary command failed: {name}")
            return result.get("data", {})

        try:
            command("open", "chrome://sandbox")
            status = command("eval", "document.body.innerText")["result"]
            for layer in (
                "PID namespaces",
                "Network namespaces",
                "Seccomp-BPF sandbox",
            ):
                assert re.search(layer + r"\s+Yes", status), layer

            command("open", page.as_uri())
            assert (
                command("eval", "document.title")["result"] == "Potato browser canary"
            )
            screenshot = directory / "page.png"
            command("screenshot", "--full", str(screenshot))
            assert screenshot.read_bytes().startswith(b"\x89PNG")

            # Hold the host PID throughout the lookup to exclude PID reuse.
            with subprocess.Popen(["/bin/sleep", "60"]) as sentinel:
                try:
                    command("open", "file:///proc/")
                    links = command(
                        "eval",
                        "JSON.stringify(Array.from(document.links, a => a.getAttribute('href')))",
                    )["result"]
                    names = {
                        str(href).rstrip("/").split("/")[-1]
                        for href in json.loads(links)
                    }
                    assert "self" in names and "1" in names
                    assert str(sentinel.pid) not in names
                    assert {"stat", "cpuinfo", "meminfo"}.isdisjoint(names)
                finally:
                    sentinel.terminate()
            if url:
                nav = json.loads(browser.browser_navigate(url, task_id=key))
                if not nav.get("success"):
                    raise RuntimeError(f"Browser navigation failed: {nav.get('error')}")
                result = browser_image(task_id=key)
                if not isinstance(result, dict) or "meta" not in result:
                    raise RuntimeError("Browser screenshot tool failed")
                shot = Path(result["meta"]["screenshot_path"])
                try:
                    with Image.open(shot) as im:
                        assert im.format == "PNG" and min(im.size) > 0
                        im.load()
                finally:
                    shot.unlink(missing_ok=True)
        finally:
            browser.cleanup_browser(key)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--url", help="Also navigate to a public site and capture it using the agent tools.")
    check(parser.parse_args().url)
    print("Private browser canary passed")
