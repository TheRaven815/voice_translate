<div align="center">

<img src="../ahenk/assets/ahenk.png" alt="Ahenk logo" width="120" />

# Ahenk

**Live-translate whatever is playing on your PC**

System audio · Microphone · Single-app audio → **text + spoken translation**

[Türkçe](../README.md) · **[English](#ahenk)**

[![Version](https://img.shields.io/badge/version-1.0.0-blue?style=flat-square)](CHANGELOG.md)
[![Python](https://img.shields.io/badge/python-3.14%2B-3776AB?style=flat-square&logo=python&logoColor=white)](https://www.python.org/downloads/)
[![Platform](https://img.shields.io/badge/platform-Windows%2010%2F11-0078D6?style=flat-square&logo=windows&logoColor=white)](#requirements)
[![License](https://img.shields.io/badge/license-MIT-green?style=flat-square)](../LICENSE)
[![Tests](https://img.shields.io/badge/tests-pytest-0A9EDC?style=flat-square)](../tests/)

</div>

> **In short:** Ahenk listens to the selected audio source, streams it to a [Gemini Live Translate](https://ai.google.dev/) session, and returns the translation as both **written transcript** and **spoken audio**. Movies, meetings, lectures, streams — a foreign language comes out of your speakers in Turkish (or your chosen language).

---

## Contents

- [Highlights](#highlights)
- [Features](#features)
- [How it works](#how-it-works)
- [Tech card](#tech-card)
- [Requirements](#requirements)
- [Setup](#setup)
- [Desktop UI](#desktop-ui)
- [Console (CLI)](#console-cli)
- [Languages](#languages)
- [API key](#api-key)
- [Local settings & files](#local-settings--files)
- [Privacy & security](#privacy--security)
- [Layout](#layout)
- [Onefile build](#onefile-build)
- [Automatic updates](#automatic-updates)
- [Tests](#tests)
- [Troubleshooting](#troubleshooting)
- [License](#license)

---

## ✨ Highlights

| | |
|---|---|
| 🎧 **3 input sources** | System audio (WASAPI loopback), microphone, or a single desktop app's audio (process-tree capture with friendly `FileDescription` names and 16×16 icons) |
| 🔄 **Seamless hot-swap** | Switch input/output devices without killing the running translation session |
| 📺 **Subtitle overlay** | Always-on-top, draggable, opacity (`20%–100%`) and font-size adjustable, optionally click-through live subtitle window |
| ⌨️ **Global shortcuts & Push-to-Talk** | Mute/unmute audio, start/stop, and **pause/resume** (`Ctrl+Shift+F8`, only while translating) while in the background + Push-to-Talk mode |
| 🌗 **Dual theme + dual UI language** | Dark / light theme; Turkish / English interface |
| 📝 **Export & search** | Save transcripts as **TXT**, **SRT**, **Bilingual SRT** (`.bilingual.srt`), **WebVTT** (`.vtt`), and **JSONL**; in-pane **`Ctrl+F` search** and smart auto-scroll lock |
| 🔇 **Dynamic dubbing & echo guard** | Automatically attenuates the source app/endpoint while translation speaks (ducking); on a shared speaker the translation is kept out of the capture, so speech is translated without gaps |
| 🔁 **Smart reconnect** | Automatic reconnection on transient network/API drops in both GUI and CLI (`reconnect.py`) for about 4 minutes with growing delays, plus a countdown and **Retry now** in the GUI; no pointless retries on permanent key/quota errors |
| 📦 **Single-file distribution** | Installer-free `Ahenk.exe` + zero-Tkinter console `Ahenk-cli.exe`; SHA-256-verified auto-updates |

---

## 🚀 Features

### Audio capture & playback

- **System audio (loopback):** everything playing on the PC via the default speaker's `[Sistem]` (System) record
- **Microphone:** automatic sample-rate and channel fallback (`48000 → 44100 → 32000 → 24000 → 16000 Hz`, stereo → mono) for `[Mikrofon]` inputs
- **Single app:** **Choose desktop app…** lists static PE `FileDescription` names and 16×16 app icons and captures only that program + its child processes (Windows build 20348+)
- **Dynamic dubbing (Audio Ducking):** automatically mutes or ducks source audio only while translation speech plays
- **Output:** speaker selection or **Hiçbiri** (None = text-only mode)
- **Live VU meter:** an independent preview monitor feeds levels from the selected input even before the session starts (optional for microphones, off while minimized)
- **Audio controls:** fixed 100% translation gain in the GUI; `--volume` and silence gate (`--vad`, e.g. `0.01`) in the CLI

### Translation experience

- **Source language:** `Otomatik` (Auto — detected by the model) or a fixed BCP-47 code
- **Target language:** 78 languages (full official Google Gemini Live Translate list below)
- **Live Pause / Resume & Push-to-Talk:** pause/resume audio sending without closing the session (`Ctrl+P` / global hotkey) or use Push-to-Talk mode
- **Custom Glossary:** define terminology hints in two-tab Settings or via `--glossary` for proper names and domain terms
- **Two panes:** **Duyulan** (Heard) and **Çeviri** (Translation) — scrolling up locks auto-scroll with a **Jump to live** pill, and **`Ctrl+F`** searches both live panes and session history
- Per-pane **Copy**, **Clear**, **Export** (`TXT`, `SRT`, `Bilingual SRT`, `WebVTT`, `JSONL`) with disk-spilled full-session export on long runs
- Arrow button swaps source ↔ target (disabled while source is Auto)
- Latency reporting: speech→translation time (ms), updated with every sentence as the median of the last five measurements

### Interface & comfort

- 960×580 dark/light modular window: left control rail + bounded transcript panes + bottom status strip
- Status dot: Ready / Connecting / Running / Paused / Stopped
- **Subtitle window:** last 1–3 translation lines, automatic hiding after speech, adjustable font size and opacity (`20%–100%` / `Ctrl+Scroll`), click-through mode, ✕ to close
- **Two-tab Settings & Conversation History:** *General* and *Audio, Glossary & History* tabs, off-thread history persistence + searchable viewer (`history.jsonl`, auto-rotated at 2 MB)
- Turkish / English UI language; window and overlay geometry are remembered
- **Yenile** (Refresh) for the device list, localized guidance for connection and device errors
- Rotating file log (`logs/ahenk.log`)

---

## ⚙️ How it works

```
Input device ── 48→16 kHz auto-rate, 20 ms ────► mono + 16 kHz PCM16 (3:1/2:1 FIR)
                                                        │
                                                        ▼
                                          Gemini Live (v1beta)
                               models/gemini-4-live-translate
                                                        │
                    ┌───────────────────┴───────────────────┐
                    ▼                                       ▼
        Speaker (24 kHz PCM16, ~80 ms            Heard / Translation panes
        preroll + 8 ms cosine fade)              (delta + cumulative merge)
```

- **Capture lives on a single daemon thread:** `soundcard` COM objects must not be shared across threads; `open_capture_recorder` sample-rate/channel fallback and hot-swap decisions run inside the audio thread.
- **Bounded memory & pre-allocated DSP:** `AudioConverter` uses pre-allocated buffers and fast-path integer decimation (`48000→16000` `3:1`, `32000→16000` `2:1`); UI text panes and log buffers stay bounded while long-session exports spill seamlessly to temp `.jsonl`.
- **Queues absorb lag:** the send queue (50) and playback queue (200) drop the oldest chunk when full. The playback queue is **not** cleared at turn end (that would chop the audio).
- **Transcript merging:** the model sends deltas and cumulative pieces; `merge_transcript` joins both correctly.
- **Echo guard:** when input and output share the same endpoint, Ahenk captures every app except itself, so the source keeps flowing while the translation plays. Before Windows build 20348, silence of equal duration is sent instead while audible translation plays; the stream stays connected. Silent output chunks do not extend this guard.
- **Resilience:** capture/playback heartbeats are watched; a dropped device is retried without killing the session. One warning line per stall burst.

---

## 🧰 Tech card

| Layer | Technology | Notes |
|---|---|---|
| 🐍 **Language** | Python 3.14+ (`asyncio.TaskGroup`) | Concurrent capture / send / receive / play pipeline |
| 🖥️ **UI** | `tkinter` (standard library) | Main window, side windows and controls live in separate modules (`ahenk/gui/`) |
| 🔊 **Audio I/O** | `soundcard` ≥ 0.4.3 (WASAPI) | Loopback + microphone + speaker enumeration and streaming |
| ➗ **DSP** | `numpy` ≥ 1.26, < 3.0 | Pre-allocated FIR + `3:1`/`2:1` fast-path / linear resampling, RMS/VU, 24 kHz PCM16 ↔ float |
| 🤖 **Translation engine** | `google-genai` ≥ 2.0, < 3.0 (`v1beta` Live API) | Live audio + dual transcript streams, glossary & custom prompt support |
| 🔑 **Configuration** | `python-dotenv` ≥ 1.0 | `.env` / environment → `GEMINI_API_KEY` loading |
| 🧪 **Testing & Lint** | `pytest` ≥ 8 + `ruff` ≥ 0.8 | Network-free mock tests + zero-Tkinter CLI check (Windows CI on 3.14) |
| 📦 **Distribution** | `pyinstaller` ≥ 6.10 + `packaging/Ahenk.spec` | Onefile `Ahenk.exe` (windowed) + zero-Tkinter `Ahenk-cli.exe` (console), SHA-256 + optional Authenticode |
| 🔄 **Updates** | Standard library (`urllib`) | GitHub Releases check, size + SHA-256 verification, atomic exe swap + rollback |

> Version ranges live in `requirements/app.txt` / `requirements/dev.txt`; `requirements/lock.txt` pins the exact versions for CI and releases. The model name can be overridden via the `GEMINI_LIVE_MODEL` environment variable or the `--model` flag (default: `models/gemini-4-live-translate`).

---

## 💻 Requirements

| | |
|---|---|
| **OS** | Windows 10/11 (for loopback and single-app capture). The microphone path may also work on Linux/macOS |
| **Python** | 3.14 or newer ([python.org](https://www.python.org/downloads/) — tick PATH during install) |
| **Network** | Gemini API access |
| **API key** | Free [Google AI Studio key](https://aistudio.google.com/apikey) |
| **Audio** | WASAPI-compatible speaker (usually the `[Sistem]` record of the default device) |

---

## 📥 Setup

Shortest path — virtualenv, dependencies, and menu in one command:

```bat
ahenk.bat
```

| Choice | Action |
|---|---|
| `1` | Run the UI (`python -m ahenk`) |
| `2` | Run the console (`python -m ahenk.cli`) |
| `3` | Onefile build (`packaging\build.bat` → `dist\Ahenk.exe`) |
| `4` | Refresh dependencies |
| `5` | Exit |

Manual setup:

```bat
py -3.14 -m venv .venv
.venv\Scripts\pip install -r requirements/app.txt
.venv\Scripts\python -m ahenk
```

Linux / macOS (microphone; loopback not guaranteed):

```sh
python3 -m venv .venv
.venv/bin/pip install -r requirements/app.txt
.venv/bin/python -m ahenk
```

> Tkinter ships with the official Windows Python installer; nothing extra to install.

---

## 🖥️ Desktop UI

`python -m ahenk` — 960×580 window, left control rail + two transcript panes.

**Left rail:**

1. Title, version chip, update button (when a new version exists), **Altyazı** (Subtitle) button, about (`ⓘ`), theme switch
2. Status dot + live VU meter
3. **Giriş / Çıkış** (Input / Output) — `[Sistem]` loopback, `[Mikrofon]` microphone, or **Choose desktop app…**; **Hiçbiri** on output = text-only
4. **Dil** (Language) — source (Auto + 78 languages) → target; arrow button swaps
5. **API anahtarı** (API key) — masked with `•`; written only on **Kaydet** (Save; the **Test** button verifies it); **Kapat** (Close) discards the edit
6. **Start / Stop / Pause (`Ctrl+P`)** — devices, languages, and key fields lock while running; device changes apply via hot-swap, and **Pause** holds audio sending without dropping the session
7. **Two-tab Settings:** *General* (UI language, API key, Dynamic Dubbing / Ducking level, Global Shortcuts + Push-to-Talk) and *Audio, Glossary & History* (subtitle opacity `20%–100%`, line count and hide delay, Custom Glossary, Conversation History Viewer)

**Panes:** Heard | Translation — Copy / Clear / Export (`TXT`, `SRT`, `Bilingual SRT`, `WebVTT`, `JSONL`) on each; auto-scroll locks when scrolled up (**Jump to live**) with **`Ctrl+F`** search. Bottom strip shows the `[bilgi]` / `[uyarı]` / `[hata]` log.

**Subtitle window:** small, always on top, and draggable; font-size (`Ctrl+Scroll` for opacity), click-through, close, and bottom-right resize controls appear on hover. It shows the latest subtitle lines that fit its height.

**Single-app audio:** open the target program first → pick **Choose desktop app…** from the input list → choose the program with friendly `FileDescription` labels and 16×16 icons. Only that process tree is captured. If the app exits or restarts, Ahenk never falls back to system audio silently; select it again. Background-only processes and window titles are never read.

> **Tip — echo prevention:** when the translation plays on the captured speaker, Ahenk captures every app except itself, so speech during playback is translated too. This also picks up sound playing on other speakers. It needs Windows build 20348 or newer (not Windows 10): on older versions the input is filled with silence while the translation plays and that speech is not translated. The log shows a warning; use headphones or select **Hiçbiri** (text-only).

---

## ⌨️ Console (CLI)

```bat
.venv\Scripts\python -m ahenk.cli --help
.venv\Scripts\python -m ahenk.cli --list-devices
.venv\Scripts\python -m ahenk.cli --dst tr
.venv\Scripts\python -m ahenk.cli --mic --src en --dst tr
.venv\Scripts\python -m ahenk.cli --device Headphones --src auto --dst de
```

| Flag | Default | Description |
|---|---|---|
| `--src` | `auto` | Source BCP-47 code or `auto` |
| `--dst` | `tr` | Target BCP-47 code |
| `--device` | none | Input/loopback device name substring |
| `--output` | none | Output speaker name substring |
| `--mic` | off | Capture microphone instead of system audio |
| `--text-only` | off | Text-only translation, no speaker output |
| `--no-interactive` | off | Run without reading console stdin; Ctrl+C only |
| `--list-devices` | — | Print speakers / loopback / mics, then exit |
| `--list-langs` | — | Print supported languages and codes, then exit |
| `--version` | — | Print version and exit |
| `--json` | off | Line-by-line streaming JSON (JSONL) for scripting |
| `--log` | none | Log console output to a file; speech is written sentence by sentence and a missing folder is created |
| `--vad` | `0.0` | RMS silence-gate threshold (`0.0`–`1.0`, e.g. `0.01`); below-threshold audio is replaced with silence without dropping packets |
| `--volume` | `1.0` | Translation audio gain (`0.0`–`2.0`) |
| `--glossary` | none | Custom glossary entries (newline / `;` separated or `@file.txt`) |
| `--prompt` | none | Extra system instruction for translation style |
| `--model` | default | Gemini Live model name |
| `--api-key` | none | Visible in shell history and the process list; prefer `GEMINI_API_KEY`, `.env` or the UI |

Stop with `q` + Enter or Ctrl+C (direct Ctrl+C in `--no-interactive` mode). `ahenk.cli` / `Ahenk-cli.exe` imports zero `tkinter` or `gui` modules and automatically reconnects on transient network drops. In `--json` mode, `heard / trans / latency / detected_src / log` lines are emitted.

---

## 🌍 Languages

Source: **Auto + 78 languages**. Target: **78 languages** — the full official Google Gemini Live Translate list ([languages.py](../ahenk/core/languages.py); run `python -m ahenk.cli --list-langs` for the full CLI code table).

Frequently used languages appear at the top:

| UI name | Code | UI name | Code |
|---|---|---|---|
| English (`İngilizce`) | `en` | Japanese (`Japonca`) | `ja` |
| Turkish (`Türkçe`) | `tr` | Chinese (Simplified) | `zh-CN` (`zh-Hans`) |
| German (`Almanca`) | `de` | Chinese (Traditional) | `zh-TW` (`zh-Hant`) |
| French (`Fransızca`) | `fr` | Korean (`Korece`) | `ko` |
| Spanish (`İspanyolca`) | `es` | Hindi (`Hintçe`) | `hi` |
| Italian (`İtalyanca`) | `it` | Polish (`Lehçe`) | `pl` |
| Portuguese (Brazil / Portugal) | `pt-BR` / `pt-PT` | Ukrainian (`Ukraynaca`) | `uk` |
| Russian (`Rusça`) | `ru` | Indonesian (`Endonezce`) | `id` |
| Arabic (`Arapça`) | `ar` | Vietnamese (`Vietnamca`) | `vi` |
| Dutch (`Felemenkçe`) | `nl` | Swedish (`İsveççe`) | `sv` |

<details>
<summary>57 additional supported languages</summary>

Afrikaans (`af`), Akan (`ak`), Albanian (`sq`), Amharic (`am`), Armenian (`hy`), Azerbaijani (`az`), Basque (`eu`), Belarusian (`be`), Bengali (`bn`), Bulgarian (`bg`), Burmese / Myanmar (`my`), Catalan (`ca`), Croatian (`hr`), Czech (`cs`), Danish (`da`), Estonian (`et`), Filipino (`fil`), Finnish (`fi`), Galician (`gl`), Georgian (`ka`), Greek (`el`), Gujarati (`gu`), Hausa (`ha`), Hebrew (`he`), Hungarian (`hu`), Icelandic (`is`), Javanese (`jv`), Kannada (`kn`), Kazakh (`kk`), Khmer (`km`), Kinyarwanda (`rw`), Lao (`lo`), Latvian (`lv`), Lithuanian (`lt`), Macedonian (`mk`), Malay (`ms`), Malayalam (`ml`), Marathi (`mr`), Mongolian (`mn`), Nepali (`ne`), Norwegian (`no`, `nb`), Persian (`fa`), Punjabi (`pa`), Romanian (`ro`), Serbian (`sr`), Sindhi (`sd`), Sinhala (`si`), Slovak (`sk`), Slovenian (`sl`), Sundanese (`su`), Swahili (`sw`), Tamil (`ta`), Telugu (`te`), Thai (`th`), Urdu (`ur`), Uzbek (`uz`), Zulu (`zu`).

</details>

With source **Otomatik** (`auto`), `language_codes` is left empty and the model detects the language; there is no Auto on the target. Right-to-left (RTL) text direction is supported for Arabic, Persian, Hebrew, Sindhi, and Urdu output.

---

## 🔑 API key

No key ships in the repo. Create a free one in [AI Studio](https://aistudio.google.com/apikey).

Priority (`config.resolve_api_key`):

1. CLI `--api-key` (shell history; avoid)
2. `GEMINI_API_KEY` — environment variable or project-root `.env` (`python-dotenv`)
3. Saved `config.json` → `api_key` (UI Save; an environment key takes priority and is never written to disk; the UI **Test** button validates the key against the real Live model)

`.env` example — **do not commit** (gitignored):

```
GEMINI_API_KEY=your-key-here
```

> If a key leaks, revoke it in AI Studio. Never paste it into screenshots, issues, PRs, or `--api-key`. The `sk-test` / `sk-live-1` strings in tests are fake.

---

## 📁 Local settings & files

Not in git. Tests override the path with `VOICE_TRANSLATE_CONFIG` (or `AHENK_CONFIG`).

| OS | Config file |
|---|---|
| Windows | `%APPDATA%\Ahenk\config.json` |
| Linux / macOS | `$XDG_CONFIG_HOME/Ahenk/config.json` or `~/.config/Ahenk/config.json` |

Same folder: `logs/ahenk.log` (rotating log, 1 MB × 2 backups) and `history.jsonl` (session history, rotated at 2 MB). While dubbing, `dub_restore.json` also holds the original levels of ducked audio; if Ahenk crashes, the next start restores them and removes the file.

| Topic | Behavior |
|---|---|
| 🔒 **Key storage** | Encrypted with Windows DPAPI (`CryptProtectData`, user-tied) on Windows; `0600` file permissions on Unix |
| 🧾 **Stored fields** | `api_key`, `input_device`, `input_application`, `output_device`, `src_lang`, `dst_lang`, `theme`, `ui_lang`, window/overlay geometry, `overlay_alpha`, `overlay_open`, `overlay_lines`, `overlay_hide_s`, `transcript_font_size`, `glossary`, `dub_mute_source`, `dub_background`, `dub_ducking`, shortcuts + `push_to_talk`, `save_history` |
| 🛡️ **Corrupt file** | Each corrupt version is kept as a `.bak` copy and recoverable fields are restored; unknown fields are preserved |
| 🔒 **Unreadable file** | Retried briefly; if it still cannot be read at startup, defaults are used and the file is never overwritten |

---

## 🔐 Privacy & security

- Captured audio and the translation go to Google. Model: `models/gemini-4-live-translate`. Billing and quotas follow the [Gemini API](https://ai.google.dev/) terms.
- The key and preferences live only in this machine's `config.json`.
- The tree contains no real key, `.env`, or `config.json`. Ignored: `.env`, `.env.*`, `config.json`, `.venv/`, `dist/`, `build/`, `*.spec`, `*.exe`.
- Git history was scanned; no real keys. Commit email is GitHub noreply.

> This app sends your audio to a third-party API. Do not use it on sensitive content unless you accept that.

---

## 🗂️ Layout

```
ahenk.bat             venv + menu + build launcher
ahenk/                application package
├─ main.py            desktop entry (python -m ahenk)
├─ cli.py             console UI (python -m ahenk.cli); zero Tkinter
├─ core/              basics used by every layer
│  ├─ config.py       settings file, DPAPI encryption, key priority
│  ├─ i18n.py         interface texts (tr/en)
│  ├─ languages.py    language name → BCP-47, RTL support
│  ├─ logger.py       file log and conversation history (history.jsonl)
│  ├─ errors.py       error types shared between layers
│  └─ meta.py         version, title, author
├─ audio/             sound
│  ├─ devices.py      device list, sample-rate/channel fallback, matching
│  ├─ device_watch.py hot-plug and default-device changes
│  ├─ capture.py      capture path, echo guard, silence gate
│  ├─ playback.py     translation playback, catch-up speed
│  ├─ dsp.py          resampling, PCM16 ↔ float, fades
│  ├─ applications.py visible desktop apps and their names
│  ├─ process_audio.py single-app audio capture
│  └─ source_mute.py  dynamic dubbing: lowering and restoring the source
├─ translation/       translation
│  ├─ loop.py         Gemini session: connect, send → receive, device swaps
│  ├─ reconnect.py    retry policy (UI + console)
│  ├─ latency.py      speech → translation time measurement
│  └─ export.py       TXT, SRT, bilingual SRT, WebVTT, JSONL
├─ system/            Windows services: hotkeys, notifications, single instance, COM
├─ update/            updates
│  ├─ updater.py      version check, SHA-256, exe swap and rollback
│  └─ changelog.py    release notes reader
├─ gui/               Tkinter interface
│  ├─ app.py          main window, message queue, shutdown
│  ├─ theme.py        palette, scaling, fonts
│  ├─ paint.py        showing windows and bulk changes in a single frame
│  ├─ win32.py, png.py Win32 and PNG helpers
│  ├─ panels/         parts of the main window: session, devices, transcript, dubbing, theme
│  ├─ windows/        settings, history, subtitles, app picker, about, updates, release notes
│  └─ widgets/        buttons, dropdown, slider, search bar, app list
└─ assets/            icon and logos
docs/                 release notes, contributing and security guides, to-do list, English README
packaging/            Ahenk.spec, build.bat, exe entry scripts, exe version info
requirements/         app.txt (app), dev.txt (development), lock.txt (pinned for CI and releases)
tests/                same folders as ahenk/ plus ui/ (no network; device test may skip)
```

Dependencies point one way: `gui` → `translation` → `audio` → `system` → `core`. `update` only uses `core`. A lower layer never imports a higher one; `tests/test_structure.py` enforces this.

---

## 📦 Onefile build

`ahenk.bat` → `3`, or directly:

```bat
.venv\Scripts\python -m pip install pyinstaller
.venv\Scripts\python -m PyInstaller --noconfirm --clean packaging/Ahenk.spec
```

Outputs: `dist\Ahenk.exe` (UI), `dist\Ahenk.exe.sha256`, and `dist\Ahenk-cli.exe` (console). `dist/`, `build/`, and `*.exe` are gitignored. The exe still asks for *your* Gemini key; nothing is baked in.

---

## 🔄 Automatic updates

Automatic updates run only in the Windows onefile `Ahenk.exe` distribution. The app checks the latest stable GitHub Release at startup; users can also select **About → Check for updates**.

**What changed?** When a new version is found, a **v… ready** button appears in the main window. It opens a window with the notes of every version released after yours, in the interface language; **Update now** starts the installation and **Later** closes the window. Notes for the installed version are under **About → What's new**. If the notes cannot be loaded, you can still update.

After approval:

1. Only `Ahenk.exe` from `TheRaven815/voice_translate` is downloaded (allowed GitHub hosts + URL scheme checks).
2. File size and the GitHub asset digest or SHA-256 from `Ahenk.exe.sha256` are verified.
3. The running app closes, the exe is replaced atomically, and the new release starts.
4. The previous exe is restored automatically when new-release startup cannot be confirmed.

The repository must be **public** because clients call the GitHub API without credentials. To publish, set the same version in `ahenk/core/meta.py`, `pyproject.toml`, and `packaging/version_info.txt`, add `### Türkçe` and `### English` notes under a `## vX.Y.Z — date` heading in `docs/CHANGELOG.md`, then push a `vMAJOR.MINOR.PATCH` tag:

```bat
git tag v1.0.0
git push origin v1.0.0
```

`.github/workflows/release.yml` runs tests, builds the onefile exes, optionally signs them with `signtool` when `WINDOWS_CERT_PFX_BASE64` is configured, creates SHA-256 files, and uploads artifacts to a GitHub Release. The release page text comes from `docs/CHANGELOG.md`, and the update window shows the same text. The release stops if versions differ or either language is missing. Drafts and prereleases are not offered to clients.

> SHA-256 prevents transfer corruption and unexpected files. Adding the `WINDOWS_CERT_PFX_BASE64` and `WINDOWS_CERT_PASSWORD` repository secrets enables automatic Windows Authenticode signing.

---

## 🧪 Tests

No network — the client is faked.

```bat
.venv\Scripts\python -m pytest
.venv\Scripts\python -m ruff check .
```

| File | Coverage |
|---|---|
| `tests/core/test_config.py` | Save, key priority, corrupt-JSON recovery |
| `tests/ui/` | Start, panes, pause/resume, search, export, app icons, bounded memory |
| `tests/test_structure.py` | Dependency direction between layers |
| `tests/test_cli.py` | Console flags, JSONL streams, zero-Tkinter & auto-reconnect |
| `tests/core/test_logger_i18n.py` | Logging, history, localization parity |
| `tests/update/` | Version selection, SHA-256, atomic replacement, rollback, release notes |
| `tests/translation/test_live_translate.py` | Resampling/FIR fidelity, transcript merging, rate fallback, fake session |
| `tests/audio/test_source_mute.py` | Dynamic dubbing, ducking, process-tree caching |
| `tests/translation/test_connection_recovery.py` | Smart reconnection backoff and notification thresholds |

`test_duplex_with_real_devices_stays_alive` needs real devices; it skips otherwise (`-m "not device"` skips it in CI).

---

## 🛠️ Troubleshooting

| Symptom | Fix |
|---|---|
| `GEMINI_API_KEY bulunamadı` (not found) | Get an AI Studio key; add via `.env`, environment, or UI Save / Test |
| `Loopback cihaz bulunamadı` (no loopback device) | Check the Windows speaker device; hit **Yenile** (Refresh); try another output |
| App picker is empty | Open the app and click **Refresh** in the picker; it needs a visible window and desktop process |
| Selected app exited | Reopen it and select it again through **Choose desktop app…** |
| Choppy / delayed audio | Set output to **Hiçbiri** (None) and watch the text; check network and API quota |
| Heard but no translation | Check the target language and model access (`gemini-4-live-translate`) |
| Microphone won't open at 48 kHz | Ahenk automatically tries `48000 → 44100 → 32000 → 24000 → 16000 Hz` and stereo → mono fallback; if all fail, check driver/format in Windows Recording settings |
| Short-drop warning | Common on wireless devices, the stream continues; review device/drivers if it persists |
| Python not found | [python.org](https://www.python.org/downloads/) — tick PATH in the installer |
| No Tk window | `python -m ahenk` — tkinter is bundled with the official Windows installer |
| Build failure | `ahenk.bat` → `4` then `3`; antivirus must not lock `dist\` |

---

## 📄 License

This project is licensed under the [MIT License](../LICENSE).

Other documents: [Release notes](CHANGELOG.md) · [Contributing](CONTRIBUTING.md) · [Security](SECURITY.md) · [To-do (Turkish)](YAPILACAKLAR.md)

<div align="center">

**Ahenk 1.0.0** · Enes Eliağır · [Report an issue](https://github.com/TheRaven815/voice_translate/issues) · [Releases](https://github.com/TheRaven815/voice_translate/releases)

</div>
