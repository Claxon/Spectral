"""Build the release zip: dist/Spectral-v<VERSION>-win64.zip

    C:/Python313/python.exe release.py

Builds into build/release, not dist/SpectrumAnalyzer, so a copy running from dist (and the
licence and settings saved beside it) is left alone. Then publish it:

    gh release create v<VERSION> dist/Spectral-v<VERSION>-win64.zip --target master
    cd ../NovaUpdater; npm run publish -- spectral
"""

import subprocess
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "build" / "release"
APP = OUT / "SpectrumAnalyzer"
# Written by the app as it runs. A release must never carry them: they would replace the
# person's own on every update, and license.json would ship a Pro key.
STATE = {"imgui.ini", "imgui_compact.ini", "layout.version", "app_prefs.json", "settings.json",
         "spectrum_analyzer.ini", "crash.log", "license.json", "license.key"}


def main() -> None:
    version = (ROOT / "VERSION").read_text(encoding="utf-8").strip()
    subprocess.run([sys.executable, "-m", "PyInstaller", "--noconfirm",
                    "--distpath", str(OUT), "--workpath", str(ROOT / "build" / "release-work"),
                    str(ROOT / "SpectrumAnalyzer.spec")], cwd=ROOT, check=True)
    files = [p for p in APP.rglob("*") if p.is_file()]
    stray = [str(p) for p in files if p.name.lower() in STATE]
    if stray:
        sys.exit("Runtime state in the build, not zipping: " + ", ".join(stray))
    target = ROOT / "dist" / f"Spectral-v{version}-win64.zip"
    target.parent.mkdir(exist_ok=True)
    tmp = target.with_suffix(".tmp")
    with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as z:
        for p in files:
            z.write(p, p.relative_to(OUT))
    tmp.replace(target)
    print(f"{target} ({target.stat().st_size / 1048576:.1f} MB)")


if __name__ == "__main__":
    main()
