# Spectral — project guide for Claude

Real-time audio spectrum analyzer for **Windows**. Captures system audio via WASAPI
loopback, runs FFT-based DSP, and renders live bar graphs / waveforms / spectrograms
through Dear ImGui (imgui-bundle + ImPlot). Ships as a standalone Windows exe built
with PyInstaller. Repo: https://github.com/Claxon/Spectral

## Run / build / release

- **From source:** `pip install -r requirements.txt` then `python main.py`
- **Launch the built exe:** `Spectral.bat` (local, untracked — runs `dist/SpectrumAnalyzer/SpectrumAnalyzer.exe`)
- **Build:** `python -m PyInstaller --noconfirm SpectrumAnalyzer.spec`
  → one-folder build in `dist/SpectrumAnalyzer/`. Requires **Python 3.13 at `C:/Python313`**
  (the spec pins native binary paths there).
- **Release:** bump `VERSION`, run `C:/Python313/python.exe release.py` (builds in `build/release`,
  refuses to zip runtime state such as `license.json`, writes `dist/Spectral-v<version>-win64.zip`),
  then `gh release create vX.Y.Z <zip> --target master` **and**, in `E:\DEVELOPMENT\NovaUpdater`,
  `npm run publish -- spectral`. Don't build a release into `dist/SpectrumAnalyzer`: that wipes the
  Pro key and settings of the copy run from there.

## Nova Updater

App id `spectral`, a **free** app in the library with Pro as its upgrade (`store` block in KeyForge's
`catalog.ts`; `spectral` in NovaUpdater's `apps.json`). `nova_updater.py`:
- A packaged build registers at each start (`%LOCALAPPDATA%\NovaUpdater\apps\spectral.json`, kind `zip`).
- Nova Updater writes the account's key to `%APPDATA%\Spectral\license.key`. `license.adopt_nova_key()`
  takes it at startup and every 5 s in free mode, never over a working key. A key removed in the app
  is remembered as `ignored` in `license.json` so it doesn't come straight back.
- Spectral never installs Nova Updater itself (the site promises no installer); the License menu offers it.

### SpectrumAnalyzer.spec — settings that must stay (each fixes a real crash/issue)
- Exclude Qt bindings (`PyQt5/6`, `PySide2/6`) — env has several; PyInstaller refuses two.
- `collect_all('pydantic')` + `collect_all('pydantic_core')` — imported transitively by
  `imgui_bundle.imgui_pydantic`; excluding them crashes at startup.
- `collect_all('cryptography')` and **do not** add `cryptography` to `excludes` — it powers
  offline KeyForge licence verification (Ed25519); its Rust/cffi backend must ship.
- `keyforge.config.json` is bundled via `datas` (public key + tier map; safe to ship).
- Do **not** exclude `unittest`/`doctest` — `numpy.testing` needs `unittest`.
- `upx=False` (distribution reliability / fewer AV false positives).
- `icon='spectral.ico'`; `hiddenimports` includes `app_icon_data`.

## Licensing (KeyForge)

`license.py` gates "Pro" features via **KeyForge** (self-hosted; live server at
`https://sales.novareaction.com`). Product id `spectral`, one-off **perpetual** Pro
tier at £15. Keys are `KF1.<payload>.<ed25519-sig>` verified **fully offline** against
the public key embedded in `keyforge.config.json` — the app never calls the server to
check a licence (only an opportunistic `/revocations` fetch that never locks out when
offline). Buy page: `PURCHASE_URL` → `<serverUrl>/checkout/spectral`.

- **No secret in the code:** a valid key can't be forged without the server's private
  key, so `license.py` carries no developer unlock and is safe to commit as-is. To run
  Pro locally, activate a real perpetual key minted from the server — it lands in
  `license.json` (gitignored), not in the source.
- The product/tiers/checkout copy live in KeyForge's `apps/server/src/catalog.ts`
  (`E:\DEVELOPMENT\LicensingAPI`); changing them needs a server redeploy.
- `is_pro` maps to `tierAtLeast("pro")`; granular feature ids
  (`advanced-views`/`dsp`/`peak-hold`/`spectrogram`/`multi-analyzer`) are available via
  `license.has("...")` for future per-feature gating.

## Marketing site & monetisation (MONEY-8)

Spectral is sold **freemium, one-time**: **Free** (Bar view + L/R level meters + OBS
overlay + compact/themes, forever) vs **Pro £15 one-time perpetual** (the other six
visualisations — Line, Spectrogram, Waterfall, 3D Waterfall, Radial, Scope/Combined —
plus full DSP controls, peak-hold meters and multiple analyzers). Catalog: `spectral`
in KeyForge `apps/server/src/catalog.ts`. Checkout is **live**: `https://sales.novareaction.com/checkout/spectral`.

- `site/` — self-contained static marketing site (`index.html` + `assets/logo.png` +
  `assets/favicon.ico`; no build step, no external requests). Dark themed, responsive,
  reduced-motion aware. The hero shows a **live animated `<canvas>` Bar-view illustration**
  + peak-hold meters (pure JS, captioned as an illustration); the "Views" gallery renders
  each visualisation mode as inline SVG.
- **Download button → GitHub releases** (`https://github.com/Claxon/Spectral/releases/latest`).
  The repo is **public** and the latest release (**v1.3.0**, `Spectral-v1.3.0-win64.zip`)
  already exists, so the button resolves. No VPS-hosted zip needed.
- **Buy button → the live checkout** (`/checkout/spectral`).
- **Deploy target:** `https://spectral.novareaction.com` on the secondconflict VPS,
  nginx vhost `aa-spectral-marketing.conf`, served via the Cloudflare `*.novareaction.com`
  wildcard (+ wildcard TLS). The subdomain already resolves through the wildcard — **no
  Cloudflare/DNS change needed.** Site files are uploaded to
  `/var/www/vhosts/secondconflict.com/spectral-site`; the vhost conf is **staged** in that
  dir. Go-live (install the conf into `/etc/nginx/conf.d/` + `killall -HUP nginx`) is the
  one classifier-gated, user-run step — the same nginx reload also activates Pixonier.

## Persistence (saved on graceful window close; force-killing skips the save)

- **Layout:** `imgui.ini` (normal mode) and `imgui_compact.ini` (compact mode), via
  `io.set_ini_filename(...)`. The two modes use separate files so they never overwrite
  each other.
- **Window size/position:** hello_imgui `restore_previous_geometry`, stored in
  `Spectrum_Analyzer.ini` next to the exe (`ini_folder_type = app_executable_folder`).
- **Per-analyzer settings:** `settings.json` (`config.py`, saved on change + exit).
- **App-level View toggles** (Show FPS, Always on Top, Compact Mode): `app_prefs.json`.
- **Default-layout control:** `LAYOUT_VERSION` + a `layout.version` marker file force a
  one-time layout reset when the built-in default changes. On a normal run the default
  is only rebuilt when no real layout is loaded (self-heals; never floats by default).

## imgui-bundle API gotchas (current version)

- `imgui.IntPtr` was **removed**. `dock_builder_split_node(id, dir, ratio)` now returns a
  `DockBuilderSplitNodeResult` with `.id_at_dir` / `.id_at_opposite_dir`.
- **`imgui.get_id()` is scope-dependent.** The dockspace id used to build the default
  layout MUST be computed inside the dockspace window (same scope as `dock_space()`),
  or the layout targets a phantom node and windows float into a separate OS window.
- Use `imgui.internal.DockNodeFlagsPrivate_.dock_space` when adding the dockspace node,
  and `...no_window_menu_button` on `dock_space()` to drop the tab-bar ▼ button.

## Features / behavior notes

- **Compact mode:** `View → Compact Mode` or `--compact` CLI flag. Hides the settings
  panel, trims padding, docks the spectrum large with a slim Levels strip.
- **Always on Top:** `_sync_always_on_top` resolves the real HWND (viewport native handle,
  falling back to the process's top-level window) and calls `SetWindowPos` with correct
  64-bit `argtypes`.
- **Window/taskbar icon:** set at runtime via `glfw.set_window_icon` from RGBA pixels
  embedded (base64) in `app_icon_data.py` — no Pillow at runtime (Pillow is excluded).
  Regenerate `spectral.ico` / `icon.png` / `app_icon_data.py` from a source image if the
  art changes. `icon.png` (256px) is the kept source.
- **Crash diagnostics:** `main()` writes a traceback to `crash.log` next to the exe on any
  unhandled exception (windowed builds have no console).

## Verifying a windowed build actually works

A windowed PyInstaller app keeps its process alive while showing an **error dialog**, so
"process still alive" is NOT proof of success. Enumerate the process's top-level window
class: `GLFW30` = real app window (OK); `#32770` titled "Unhandled exception in script" =
crash. Also note the **2.5s splash screen** shows a window first — wait >3s before judging.

## Module map

`main.py` app + windowing/layout/menus · `config.py` AppConfig + settings/prefs/ini paths ·
`audio_capture.py` WASAPI/sounddevice capture + device monitor · `dsp.py` FFT/windowing/
weighting · `renderer.py` ImPlot drawing + level meters · `settings_ui.py` settings panel ·
`themes.py` color themes · `license.py` Pro gating · `nova_updater.py` version + Nova Updater registration ·
`release.py` release zip · `obs_server.py` Flask OBS overlay
server · `ring_buffer.py` audio ring buffer · `app_icon_data.py` embedded icon pixels.
