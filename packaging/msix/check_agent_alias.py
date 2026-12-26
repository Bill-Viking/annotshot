"""Smoke-test Store activation after registering a disposable MSIX on Windows.

Run as the user who registered the package, from an unpackaged terminal:

    python packaging/msix/check_agent_alias.py --version 0.4.7

Repeat after an in-place update with the new version. This uses the stable
Windows alias and checks that an external caller sees a fresh receipt from
the expected packaged build. It requires no assistant or screen access.
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path


def check_alias(alias: Path, profile: Path, version: str) -> None:
    # MSIX can redirect new files under AppData (including the usual TEMP).
    # Exercise quoting and Unicode in a fresh folder visible to both processes.
    with tempfile.TemporaryDirectory(dir=profile, prefix="Annotshot probe ") as tmp:
        request = Path(tmp) / "résumé 1.json"
        request.write_text('{"version":1,"action":"probe"}', encoding="utf-8")
        receipt = request.with_suffix(".result") / "result.json"
        deadline = time.monotonic() + 60
        subprocess.run([str(alias), "--agent", str(request)], check=True, timeout=60)
        # Windowed activation can return before the receipt is published.
        while not receipt.is_file():
            if time.monotonic() >= deadline:
                raise RuntimeError("The Store alias produced no visible result.json")
            time.sleep(0.1)
        result = json.loads(receipt.read_text(encoding="utf-8"))
        if not isinstance(result, dict) or result.get("ok") is not True:
            raise ValueError("The Store probe failed")
        if type(result.get("protocol")) is not int or result["protocol"] != 1:
            raise ValueError("Unexpected assistant protocol")
        if result.get("packaged") is not True or result.get("app_version") != version:
            raise ValueError(f"Expected the packaged Annotshot {version} build")
        if any(type(result.get(k)) is not bool for k in ("enabled", "capture_enabled")):
            raise ValueError("Missing or invalid assistant settings in the receipt")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--version", required=True, help="Expected Annotshot version, e.g. 0.4.7")
    args = parser.parse_args()
    if sys.platform != "win32":
        parser.error("Run on Windows after registering the package")
    alias = Path(os.environ["LOCALAPPDATA"]) / "Microsoft/WindowsApps/annotshot-agent.exe"
    try:
        check_alias(alias, Path.home(), args.version)
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as exc:
        print(f"Store alias check failed. Check registration and App execution aliases. {exc}",
              file=sys.stderr)
        return 1
    print(f"Store alias launched packaged Annotshot {args.version}. Protocol 1 receipt verified.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
