# Basalt Launcher

[![version](https://img.shields.io/badge/version-0.3.11--dual.21-blue)](https://github.com/WinLArthur/basalt-launcher/releases)
[English](README.en.md) · [简体中文](README.md)

> **Multi-GPU fork**: this repository is the independently released fork [WinLArthur/basalt-launcher](https://github.com/WinLArthur/basalt-launcher) based on upstream [Hjialiang/basalt-launcher](https://github.com/Hjialiang/basalt-launcher) v0.3.4, with multi-GPU support and the floating monitor window added. Its version carries a `dual` suffix; builds and downloads are on this repository's [Releases](https://github.com/WinLArthur/basalt-launcher/releases).

A Windows GUI launcher for the [Basalt](https://github.com/jesdga95/basalt) inference engine: manage engine versions, pick `.basalt` model packs, tune launch parameters, watch hardware and engine metrics, and expose it on your LAN when needed. **It is not a chat product** — point your own agent or client at `http://127.0.0.1:8080/v1`.

Since 0.3.0 the UI runs in a **WebView2 window**: no extra Edge instance, no browser extensions, no first-run/import prompts.

## Why use it

- **One exe, ready to run** — CPython is bundled; nothing to install
- **Clean window** — no browser chrome, extensions or first-run popups; built-in / Edge / browser / do-not-open modes
- **Full engine lifecycle** — `engines\` repository, version switch, update checks, mirror downloads, zip install, removal
- **Self-check that repairs** — Python and CUDA/cuBLAS problems fixed in one click with progress; engines with `uv.lock` get their own `.venv` at the pinned versions
- **Auto-save** — every setting is stored as you change it

## Install

Latest: **[v0.3.11-dual.21](https://github.com/WinLArthur/basalt-launcher/releases/tag/v0.3.11-dual.21)**

1. Download `BasaltLauncher-v0.3.11-dual.21-windows-x64.zip`
2. Extract to a writable folder (avoid `C:\Program Files` unless running as admin)
3. Run `BasaltLauncher\BasaltLauncher.exe`

```
BasaltLauncher\
├─ BasaltLauncher.exe    bundles CPython; double-click to run
├─ data\                 settings/logs/WebView2 data, created on first run
└─ engines\              engine versions live here (default repository)
```

Install or select an engine under **Engine management**, import a `.basalt` pack under **Models**, then start it from **Run**.

Notes:

- The built-in window needs the **WebView2 Runtime** (bundled with Windows 11; installed with Edge on Windows 10). If missing, the launcher falls back to an Edge app window, then the default browser
- Only the engine (`basalt.exe serve`) needs Python 3.12–3.14 and its dependencies; Self-check lists what is missing or differs from `uv.lock`, and can install it
- The exe is unsigned; choose "Run anyway" if SmartScreen warns

## Interface

![Overview](docs/overview-en.png)

![Run](docs/run-en.png)

![Monitor](docs/monitor-en.png)

## Features

### Overview

Engine and model side by side: version, pid, port, uptime, size, context, KV, load state, file paths. Below it: decode/prefill speed, draft hit rate, VRAM and RAM usage, the popular `.basalt` list and the engine log.

### Engine management

- **Repository**: defaults to `engines\` next to the launcher (created on first run); can point at another disk or NAS
- **Version detection and switching**: finds `basalt-v*` inside the repository; a repository root or a specific version folder both work
- **Update checks**: queries GitHub directly, prereleases included
- **Downloads**: domestic mirrors (ghproxy, ghfast, hub.gitmirror, gh-proxy), live progress, cancel at any time, sha256 verification, automatic extraction; failures never damage the current install
- **Local zip install**: pick a zip, no manual extraction needed
- **Removal**: drop the record only, or delete the files too

![Engine management](docs/engines-en.png)

### Models

Scans model folders for `.basalt` packs, imports them manually, sets the current model, reveals the file, removes it. Paths only — no network downloads. Supports v2 single-file packs and v3 packs in parts: select the `-01.basalt` start part, and the launcher checks that the other parts are present; importing into a model folder copies all parts of the pack.

### Run

- **Footprint estimate**: VRAM / RAM / disk, recomputed live as parameters change, with a verdict
- **Every launch parameter**: port, context, KV precision and residency, concurrency, vision, expert table I/O, speculative window, Drafter (auto / DFlash 2 / MTP / DMTP), expert cache, VRAM/RAM reserves, extra args, LAN
- **0.9.0 options**: choose the Drafter or let the engine pick by model/GPU; set **Idle conversation offload (seconds)** and **Idle conversation cache (MiB)** to use 0.9.0's idle-conversation reclamation/parking and free VRAM and expert cache
- **0.10.0 support**: the speculative window can follow the model default (Qwen4=8, Muse Glimmer 1.5=16) while preserving custom values from older settings. The footprint estimate handles the dense **Muse Glimmer 1.5 30B** (DFlash 2, nvfp4 KV, up to 1,048,576 context, split over up to 8 cards); multi-GPU options are no longer worded as two cards only.
- **0.11.0 support**: a new **tensor** GPU mode splits every layer and every expert in half across two cards (exactly two sm_120 cards; each must hold its own half of the experts, with no spill to RAM or SSD). On a 32 GB host the tensor preset explicitly sets `ram-reserve-mib=0` (load watchdog off), because 0.11 first stages the whole pack (~17.5 GiB) in host RAM; exit amane and other large-RAM programs and leave about 18 GiB available first. A new **KV disk directory** field exposes `--kv-disk` (INT8 KV only, `kv-resident≥20480`, one active conversation). The speculative window limit is now 64 (Qwen4 one card / one slot can try 32; the default stays the model default of 8). The footprint estimate understands tensor's per-card hard limit and the host-RAM staging gate, and no longer charges disk-backed KV to RAM.
- **Long-doc tuning (measured on 0.11)**: the Run page now exposes **Prefill chunk size** (`--prefill`). The Qwen4 Single-GPU preset and split fallback use `prefill=32768`: over three 260,983-token cold reads the median prefill went 16.1K→17.2K tok/s, TTFT 16.19→15.21s and total wall time 17.75→16.67s; split total went 20.19→17.82s. Short requests are essentially unchanged. Tensor keeps auto (forcing 32768/65536 is shrunk to 6144 and does not help), and 65536 was slower on one card here. Median 256K cold-read wall time on this machine: single GPU (32768) about 16.7s, split about 17.8s, tensor about 49s; use the Single-GPU preset for long documents.
- **Named profiles per model**: the Run page has a **Config profiles** picker to save multiple named launch profiles for each model (for example Daily, Long docs, Low VRAM), switch between them, save as another name, or delete. Editing launch parameters updates the active profile automatically. Switching models saves the current model's live values first and then loads the target model's last-used profile. On first upgrade the legacy flat settings become the current model's Default profile; API keys and passwords are never stored in profiles. Data lives in `data/profiles.json`
- **Control**: start / stop / restart, API key, live console
- **Recommended settings**: one click to fill a measured configuration. For Qwen4-35B-A3B there are also explicit **Single-GPU preset** and **Dual-GPU preset** buttons on this machine: single uses only GPU 0 and lets the engine keep the experts that do not fit in VRAM in system RAM; dual always uses GPU 0+1 and prefers 0.11 tensor when both cards have enough free VRAM, otherwise falls back to split and explains why; both are independent of the checkboxes. Parameters lock while the model runs
- **Multi-GPU**: per-GPU selection with peer / split working modes, see below

### Multi-GPU

- **GPU multi-select**: tick any number of NVIDIA GPUs on the Run page; the lowest index is the main GPU. Qwen4 currently supports 2 cards; 0.10.0's Muse Glimmer 1.5 supports up to 8 in split. The second GPU must also be Blackwell (RTX 50 series)
- **Working mode**: `split` puts whole layers on each selected GPU — faster decoding, but slower cold prefill of brand-new very long prompts; `peer` lets cards beyond the main one share experts — expert rows travel over PCIe, with little gain when the peer sits on a slow link (e.g. PCIe x4)
- **Second-GPU VRAM reserve**: raise it when the second GPU also drives a display or other apps (peer mode only)
- **Resident-RAM expert cap**: limits the page-locked expert cache; lower it when RAM is tight
- **Recommended settings**: dual-GPU recommendations follow the engine version, current free VRAM and available host RAM — 0.11 uses tensor only when every card has at least 12 GiB free and about 18 GiB of host RAM is available (with ram_reserve=0); otherwise it uses the split preset rechecked for 0.11 and explains why. Both use DFlash 2 and follow the model's default speculative window. Qwen4-35B-A3B also has explicit **Single-GPU preset** and **Dual-GPU preset** buttons that select GPU 0 or GPU 0+1 respectively, regardless of the current checkboxes. If tensor is short of per-card VRAM or host staging RAM, the footprint estimate fails before launch and names the gate
- The footprint estimate lists per-GPU weight / expert / budget splits; Overview and Monitor show separate load and memory rows and curves for each card

### Chat

A small self-test chat: every reply reports first-token latency, decode/prefill tok/s and draft hit rate; the stats bar summarizes the session; temperature, max output and thinking level are adjustable.

### Monitor

CPU / RAM / disk / network / GPU load / GPU memory, **each with a line chart**, plus engine metrics and an **expert map** — one cell per expert, blue = VRAM, grey = RAM, amber = SSD; bright cells were used in the last second. With multiple GPUs each card gets its own load / memory row and chart (main and second in different colours).

Network throughput, CPU frequency and disk I/O rates come from the psutil bundled into the launcher; without it those items show a "psutil required" notice and everything else keeps working.

### Settings

- **Self-check**: engine directory, Python, model folders, GPU, CUDA, port, autostart, LAN, API reachability
- **One-click repair**: Python / CUDA fixes with a progress bar and the current step
- **Window mode**: built-in WebView2 / Edge app window / default browser tab / do not open
- **Autostart and auto-run**: start in the system tray at login (no main window; click the tray icon to open it), optionally load a model
- **Close behaviour**: ask / exit and stop the engine (release all resources) / minimize to system tray when closing the window; optionally remember the choice; Edge/browser modes keep the window heartbeat timeout
- **Appearance**: light / dark / system
- **Language**: Simplified Chinese / Traditional Chinese / English / Japanese
- **Login and LAN**: access code, username/password, failure lockout, unlock
- **Model source**: HuggingFace / ModelScope, optional API key

## Window modes

| Mode | Description |
| --- | --- |
| Built-in (default) | Native WebView2 window: no browser UI, extensions or first-run prompts; on close choose exit and stop the engine, or minimize to the system tray |
| Edge app window | Fallback; own profile, keeps your browsing history clean |
| Default browser tab | Lightest: no extra process, reuses your running browser |
| Do not open | Server only, for remote or headless use |

Fallback chain:

```
WebView2 window → Edge app window → default browser
```

In the built-in window the close button first asks whether to **minimize to the floating window** (hides the main window and removes it from the taskbar, adds a system-tray icon at the bottom-right, and shows an always-on-top, borderless floating widget with 24px rounded corners. The default is a 128×128 square at the bottom-right with engine status and a rotating readout for decode speed / prefill speed / speculative decoding; its right-click **Floating window style** menu can switch to a 480×76 top-centered horizontal bar that shows all three metrics side by side. After dragging the floating window, releasing it within 48px of the current monitor's edge snaps it flush to that edge with no extra margin. The right-click menu can also reopen the main UI, adjust opacity from 30%–100%, or quit; clicking the tray icon also restores the main window) or **quit completely** (stops the engine according to the close setting). Edge and browser modes still close by heartbeat timeout. Launching again focuses the existing window instead of starting a second server.

![Settings · window](docs/settings-window-en.png)

## Engine and Python dependencies

Typical engine repository layout:

```
engines\
└─ basalt-v0.10.0-windows-x64\
   ├─ bin\basalt.exe
   ├─ serve\
   └─ requirements.txt
```

- Verified engine versions: 0.7.1 / 0.7.3 / 0.8.0 / 0.9.0 / 0.10.0 / 0.11.0. 0.11.0 adds Qwen4 dual-GPU tensor, `--kv-disk`, and wider verification windows. Its updated `uv.lock` needs a fresh engine-local Python environment; use the launcher's Python repair to create it
- The engine needs Python 3.12–3.14 with `numpy / jinja2 / pyyaml / regex / tqdm / pillow / pypdf / psutil`; since engine 0.8.0 it verifies versions against its bundled `uv.lock`, and the launcher's one-click repair builds the engine's own `.venv` at those pinned versions
- It also needs the CUDA 13 runtime and cuBLAS (`cublas64_13.dll`, `cublasLt64_13.dll`); without them it exits with `-1073741515`
- The launcher exe bundles psutil: network throughput, CPU frequency, disk I/O rates and the engine-process memory estimate on the Monitor page use it; without it those items show a notice and neither starting nor inference is affected
- Settings → Self-check verifies all of this and can repair missing Python or CUDA

## LAN access and security

Two independent gates:

1. **Access code = path prefix.** The LAN URL is `http://<host>:8799/<code>/`; requests without the prefix get a plain 404. It defeats port scanners, but it is **not** a password
2. **Single-user login.** After reaching `/<code>/` you need a username and password; local `127.0.0.1` requests skip login

Details:

- Passwords are stored as PBKDF2-HMAC-SHA256 (200k rounds, random salt) and never returned
- Sessions are `HttpOnly`, `SameSite=Lax` cookies scoped to the code prefix, kept in memory only, 24 hours by default
- Repeated failures lock the client IP (5 tries / 30 minutes by default); without a password, remote access is refused

## Languages and themes

Simplified Chinese / Traditional Chinese / English / Japanese, switched under **Settings → Appearance → Language** and remembered; the default follows the OS locale. Themes: light / dark / system, with quick pickers at the bottom of the sidebar.

![日本語](docs/overview-ja.png)

![Dark](docs/overview-dark-en.png)

![Narrow window](docs/responsive-en.png)

![Sidebar quick settings](docs/sidebar-quick-en.png)

Mechanically: Chinese is the source copy, the other locales are `"Chinese source" → "translation"` dictionaries in `web/i18n/<locale>.json`; rendered text nodes and `placeholder`/`title`/`aria-label` are replaced in place, and a `MutationObserver` keeps translating later output.

## Data and privacy

- No models, runtimes, logs or secrets are committed
- `data\` is created locally: settings, logs, run configs, WebView2 data; it is gitignored
- It contains the access code, API key and session state — never commit it
- The server binds `127.0.0.1` unless LAN access is explicitly enabled

## Running from source

```powershell
python -m pip install pywebview        # for the built-in window; without it the launcher falls back to Edge
python -m launcher.main                # or .\run.ps1 / start.bat
```

`run.ps1 -NoWindow` starts the server only; `python -m launcher.main --port 8799 --no-window` does the same.

## Build and release

Releases are a zip containing a self-contained single-file exe and two empty folders:

```powershell
python -m pip install pyinstaller pywebview psutil
powershell -ExecutionPolicy Bypass -File tools\build.ps1 -Package
# -> dist\BasaltLauncher-v<version>-windows-x64.zip (~13.8 MB)
```

Exe only: `tools\build.ps1`. Deploy to a local workspace: `tools\deploy.ps1 -Exe`.

### Verifying downloads

Releases are unsigned; SmartScreen shows "unknown publisher" on first run — choose "Run anyway". To verify integrity:

```powershell
Get-FileHash .\BasaltLauncher-v<version>-windows-x64.zip -Algorithm SHA256
```

Compare with `SHA256SUMS.txt` on the release, and verify provenance:

```bash
gh attestation verify BasaltLauncher-v<version>-windows-x64.zip --repo Hjialiang/basalt-launcher
```

The release workflow lives in `.github/workflows/release.yml`: pushing a `v*` tag builds on a clean Windows runner, writes SHA256SUMS, attaches build provenance and publishes the release. The winget manifest is at `packaging/winget/Hjialiang.BasaltLauncher.yaml`.

## Project layout

```
app.py                 entry point
launcher/
  main.py              server + single instance + watchdog + window dispatch
  window.py            window layer (WebView2 / Edge / browser fallback)
  api.py               HTTP routes, static files, login gate
  auth.py              password hashing, sessions, lockout
  engine.py            engine process, config, logs, state
  engines.py           engine repository, version scan, download/install
  fixers.py            one-click Python / CUDA repair
  models.py            .basalt scanning and validation
  planner.py           footprint estimate (VRAM/RAM/disk)
  telemetry.py         CPU/RAM/disk/GPU/engine metrics
  probe.py             self-check
  settings.py          settings and paths
  hub.py               popular model lists
  net.py               LAN address and firewall
  pyenv.py             Python discovery
web/                   index.html, app.js, style.css, i18n, icons
tools/                 build.ps1, package.ps1, deploy.ps1, regression.py, ...
packaging/winget/      winget manifest
docs/                  screenshots
```

## Development and regression

- UI text: Chinese is the source; run `python tools/extract_i18n.py` to list new strings, then add them to `web/i18n/*.json`
- New locale: copy `en.json`, translate, extend `LOCALES` in `web/i18n.js` and the Settings dropdown
- Regression: `python tools/regression.py` (launcher running, engine available) — 49 checks across the API, settings, four locales, engine start/stop, chat stats, LAN 404/401/login/logout and lockout handling
- Icons: `python tools/make_icon.py`

## License

[Apache-2.0](LICENSE). The Basalt engine, model packs, and the column geometry of the logo belong to their respective authors.
