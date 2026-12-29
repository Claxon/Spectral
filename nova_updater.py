"""Tell Nova Updater (E:/DEVELOPMENT/NovaUpdater) about this copy of Spectral.

Each start of a packaged build writes %LOCALAPPDATA%/NovaUpdater/apps/spectral.json.
Nova Updater then keeps the app up to date (it unpacks new releases over this folder
once Spectral is closed) and writes the signed-in person's Pro key to `license_key_path()`,
which license.py picks up.

Everything here is best effort: Spectral works the same without Nova Updater. It is never
installed behind the person's back (spectral.novareaction.com promises "no installer");
the License menu offers it instead.
"""

import json
import os
import sys
from pathlib import Path

APP_ID = "spectral"
APP_NAME = "Spectral"
GET_URL = "https://updates.novareaction.com/get"


def app_version() -> str:
    """The version in VERSION (bundled into the frozen build), e.g. "1.4.0"."""
    try:
        path = Path(os.path.dirname(os.path.abspath(__file__))) / "VERSION"
        return path.read_text(encoding="utf-8").strip() or "0.0.0"
    except OSError:
        return "0.0.0"


def license_key_path() -> Path | None:
    """Where Nova Updater puts the person's licence key (a bare KF1 token)."""
    base = os.environ.get("APPDATA")
    return Path(base) / APP_NAME / "license.key" if base else None


def is_installed() -> bool:
    base = os.environ.get("LOCALAPPDATA")
    return bool(base) and (
        Path(base) / "Programs" / "nova-updater" / "Nova Updater.exe").exists()


def register() -> None:
    """Write the registration file. Packaged Windows builds only."""
    base = os.environ.get("LOCALAPPDATA")
    if sys.platform != "win32" or not getattr(sys, "frozen", False) or not base:
        return
    exe = Path(sys.executable).resolve()
    body = {
        "id": APP_ID,
        "name": APP_NAME,
        "version": app_version(),
        "kind": "zip",
        "exe": str(exe),
        "dir": str(exe.parent),
        "busy": False,
    }
    key_path = license_key_path()
    if key_path:
        body["licenseFile"] = str(key_path)
    text = json.dumps(body, indent=2)
    try:
        apps = Path(base) / "NovaUpdater" / "apps"
        apps.mkdir(parents=True, exist_ok=True)
        target = apps / f"{APP_ID}.json"
        if target.exists() and target.read_text(encoding="utf-8") == text:
            return
        tmp = target.with_suffix(".tmp")
        tmp.write_text(text, encoding="utf-8")
        os.replace(tmp, target)
    except (OSError, ValueError) as e:
        print(f"Failed to register with Nova Updater: {e}")
