#!/usr/bin/env python3
"""Builds the test watchapps in fixtures/ with an installed Pebble SDK.

Usage: python3 tools/emulator/watchapps.py OUT
"""
import json
import os
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from watch import find_sdk  # noqa: E402

HERE = Path(__file__).resolve().parent
HOST = "fixture.example.com"
OTHER_HOST = "other.example.org"

INTERNET = {"name": "Internet", "parameters": {"domains": [HOST, "api.openweathermap.org", "query.yahooapis.com"]}}

# The declared permissions are None for a watchapp from before Pebble had them.
APPS = {
    "bridge": ("0a1b0001-0000-4000-8000-000000000001", "Orb Bridge", "bridge.js",
               [INTERNET, "Location", "Timeline", "ShowNotifications", "WatchMicrophone"]),
    "neighbour": ("0a1b0001-0000-4000-8000-000000000002", "Orb Neighbour", "neighbour.js", [INTERNET]),
    "old": ("0a1b0001-0000-4000-8000-000000000003", "Orb Old App", "old.js", None),
}


def build(name, out, sdk):
    uuid, title, script, permissions = APPS[name]
    folder = out / "src" / name
    shutil.rmtree(folder, ignore_errors=True)
    (folder / "src/c").mkdir(parents=True)
    (folder / "src/pkjs").mkdir(parents=True)
    main = (HERE / "fixtures/watchapp/main.c").read_text().replace("APP_TITLE", json.dumps(title))
    (folder / "src/c/main.c").write_text(main)
    shutil.copy(HERE / "fixtures/watchapp/wscript", folder / "wscript")
    common = (HERE / "fixtures/report.js").read_text()
    (folder / "src/pkjs/index.js").write_text(
        common.replace("%HOST%", HOST).replace("%APP%", name) + "\n" + (HERE / "fixtures" / script).read_text())
    (folder / "package.json").write_text(json.dumps({
        "name": f"orb-{name}", "author": "Orb tests", "version": "1.0.0", "private": True, "dependencies": {},
        "pebble": {"displayName": title, "uuid": uuid, "sdkVersion": "3", "enableMultiJS": False,
                   "targetPlatforms": ["basalt", "emery", "flint"], "watchapp": {"watchface": False},
                   "capabilities": ["configurable", "location"],
                   "messageKeys": {"ping": 0, "pong": 1, "dictate": 2, "heard": 3, "status": 4},
                   "resources": {"media": []}}}))
    venv = (sdk / ".venv").resolve()
    compiler = sorted(sdk.glob("toolchain/**/bin/arm-none-eabi-gcc"))
    env = dict(os.environ, NODE_PATH=str(sdk / "node_modules"), NOCLIMB="1")
    if compiler:
        env["PATH"] = f"{compiler[0].parent}{os.pathsep}{env['PATH']}"
    env.pop("PYTHONPATH", None)
    log = subprocess.run([str(venv / "bin/python"), str(sdk / "sdk-core/pebble/waf"), "configure", "build"],
                         cwd=folder, env=env, capture_output=True, text=True)
    if log.returncode:
        sys.exit(f"{name}: {log.stdout[-3000:]}{log.stderr[-3000:]}")
    built = next((folder / "build").glob("*.pbw"))
    target = out / f"{name}.pbw"
    with zipfile.ZipFile(built) as old, zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as new:
        for item in old.namelist():
            data = old.read(item)
            if item == "appinfo.json":
                info = json.loads(data)
                info["manifestVersion"] = 1 if permissions is None else 2
                if permissions is not None:
                    info["usesPermissions"] = permissions
                data = json.dumps(info).encode()
            # The name for a script that is not bundled from parts.
            new.writestr("pebble-js-app.js" if item == "index.js" else item, data)
    return target


def main(out):
    sdk = find_sdk()
    if sdk is None:
        sys.exit("no Pebble SDK found; set PEBBLE_SDK_HOME")
    out = Path(out).resolve()
    out.mkdir(parents=True, exist_ok=True)
    return [build(name, out, sdk) for name in APPS]


if __name__ == "__main__":
    for file in main(sys.argv[1]):
        print(file)
