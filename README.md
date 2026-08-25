# AI Interview Assistant

**Real-time AI interview copilot for Windows.** Live speaker transcription, one-click screen capture of coding problems, and streamed answers from your **Claude**, **ChatGPT**, **Gemini**, or **Grok** subscription — in an always-on-top overlay that can stay **hidden from Zoom, Google Meet, and Microsoft Teams screen share**.

[![Python](https://img.shields.io/badge/Python-3.10%2B-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![Windows](https://img.shields.io/badge/Windows-10%2F11-0078D6?logo=windows&logoColor=white)](https://www.microsoft.com/windows)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![PyQt6](https://img.shields.io/badge/GUI-PyQt6-41CD52)](https://www.riverbankcomputing.com/software/pyqt/)
[![Whisper](https://img.shields.io/badge/STT-faster--whisper-black)](https://github.com/SYSTRAN/faster-whisper)

> Desktop overlay for **technical interviews**, **coding interviews**, **system design**, and **behavioral rounds**. No API keys. No extra popup windows during a call.

---

## Why this exists

Most “AI interview” tools are browser chatbots you cannot look at while sharing your screen. This project is a **local Windows overlay** that:

- Listens to **interviewer audio from speakers / headphones** (WASAPI loopback — not your microphone)
- Transcribes **English and Urdu** with [faster-whisper](https://github.com/SYSTRAN/faster-whisper)
- Starts answering about **one second after the interviewer stops talking**
- Types the answer **word by word** so you can speak along
- Lets you **capture the screen once** when a LeetCode / HackerRank / shared-slide problem is visible — then the model reads that screenshot and solves it
- Can be omitted from **Zoom / Meet / Teams / Webex** capture using Windows `WDA_EXCLUDEFROMCAPTURE`

Use it for **mock interviews, practice, accessibility, and private notes**. Using any covert aid to deceive a hiring process may violate company policy. You are responsible for how you use it.

---

## Features

| Feature | What you get |
| --- | --- |
| **Live interview transcription** | Speaker loopback STT, bilingual (English + Urdu), sub-second partials |
| **Streaming answers** | Claude, ChatGPT (Codex), Gemini CLI, Grok Super / Plus — linked subscriptions, not API keys |
| **Spoken stall line** | A unique one-liner appears immediately while the model thinks |
| **Screen capture Q&A** | One button. One screenshot. Answer the on-screen problem. No live recording |
| **CV / resume context** | PDF, DOCX, or TXT — answers can reference your background (STAR method) |
| **Meeting stealth** | Overlay excluded from screen share; no OS message boxes; CLI helpers run without a console flash |
| **Coding mode** | Working code + time/space complexity + speak-aloud bullets |

---

## Screenshots / workflow

```text
  Interviewer speaks  →  Whisper transcribes  →  1s silence
        →  stall line on overlay  →  Claude / Grok / ChatGPT streams answer
        →  you speak it naturally

  Coding problem on screen  →  Capture screen  →  vision model reads it  →  solution
```

---

## Quick start

**Requirements:** Windows 10/11, Python 3.10+, headphones or speakers (loopback capture), and at least one of: [Claude Code](https://code.claude.com/docs/en/quickstart) · [OpenAI Codex CLI](https://github.com/openai/codex) · [Gemini CLI](https://github.com/google-gemini/gemini-cli) · [Grok CLI](https://grok.x.ai)

```powershell
git clone https://github.com/eliftsolution-svg/ai-interview-assistant.git
cd ai-interview-assistant
python -m venv .venv
.\.venv\Scripts\activate
pip install -r requirements.txt
python run.py
```

### Fix Grok subscription on this Windows PC

If **Connect** for Grok stays on “Not linked”, run (PowerShell):

```powershell
cd ai-interview-assistant
Set-ExecutionPolicy -Scope Process Bypass
.\scripts\fix-grok-on-windows.ps1
```

That script adds `%USERPROFILE%\.grok\bin` to PATH, installs Grok CLI if needed (Git Bash), runs `grok login --oauth`, verifies `~\.grok\auth.json`, then launches the app. Use `-SkipApp` for login-only, or `-SkipLogin` if you already signed in.

Then:

1. Open **Settings → Link Subscriptions** and click **Connect** for Claude, ChatGPT, Gemini, or Grok. Sign in with the same paid account. Never paste an API key.
2. Upload your CV on **CV & Profile** (optional). `sample_cv.txt` is a dummy resume for testing.
3. Keep **Hide from share** checked.
4. On **Live Assistant**, start listening. Answers appear after the interviewer pauses.
5. When a problem is on screen, click **Capture screen**. Nothing is captured until you click.

Copy `config.example.json` to `config.json` only if you want to edit defaults by hand. Local `config.json` and `subscriptions.json` are gitignored so tokens never leave your machine.

---

## How screen capture works

Capture is **manual and one-shot**. There is no continuous screenshot stream.

1. Put the question, MCQ, or coding problem on screen.
2. Click **Capture screen**.
3. The overlay hides for ~90ms, grabs every monitor as JPEG, then comes back and re-applies stealth.
4. Claude, Grok, or ChatGPT (vision) answers from that image. Gemini cannot read screenshots in this app.

If you do not click the button, the AI never sees your screen.

---

## Link subscriptions (no API keys)

| Provider | How it authenticates | Vision (screen capture) |
| --- | --- | --- |
| **Claude** (Pro / Max) | Claude Code OAuth | Yes |
| **ChatGPT** (Plus / Pro) | Codex CLI / ChatGPT token | Yes |
| **Grok** (Super / Plus) | Grok CLI session (`~/.grok/auth.json`) | Yes |

On Windows, install Grok CLI then add `%USERPROFILE%\.grok\bin` to PATH (or use **Connect** — the app also searches that folder). Tokens expire; the app refreshes them via `auth.x.ai` when a `refresh_token` is present. Re-click **Connect** if Refresh still shows Not linked.
| **Gemini** | Gemini CLI | Audio answers only |

Tokens live in official CLI stores (`~/.claude`, `~/.codex`, `~/.grok/auth.json`) plus an optional local `subscriptions.json` that **must never be committed**.

---

## Project structure

```text
ai-interview-assistant/
├── run.py                 # Launcher
├── main_gui.py            # PyQt6 overlay, typewriter, capture button, settings
├── audio_transcriber.py   # WASAPI loopback + faster-whisper STT
├── llm_assistant.py       # Claude / ChatGPT / Grok / Gemini streaming
├── subscription_auth.py   # Link paid subscriptions (no API key UI)
├── screen_stealth.py      # WDA_EXCLUDEFROMCAPTURE for Zoom / Meet / Teams
├── screen_capture.py      # One-shot multi-monitor JPEG (in memory)
├── bridge_line.py         # Unique spoken stall lines
├── cv_parser.py           # PDF / DOCX / TXT resume parsing
├── config.py              # Defaults; strips legacy API-key fields
├── config.example.json    # Safe template
├── subscriptions.example.json
├── sample_cv.txt          # Dummy resume for demos
└── docs/ARCHITECTURE.md   # Design details
```

Full design notes: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)

---

## Configuration

| Key | Default | Meaning |
| --- | --- | --- |
| `llm_provider` | `claude` | `claude` · `chatgpt` · `grok` · `gemini` |
| `claude_model` | `claude-haiku-4-5-20251001` | Fast live answers |
| `grok_model` | `grok-4.6` | Grok live answers (HTTP stream, not `grok -p`) |
| `chatgpt_model` | `gpt-4o-mini` | ChatGPT live answers |
| `hide_from_screen_share` | `true` | Exclude overlay from capture |
| `auto_generate_answer` | `true` | Answer after interviewer silence |
| `audio_source` | `speaker` | Loopback only — not the microphone |
| `preferred_language` | `Python` | Language for coding solutions |

---

## Privacy & security

- **No API keys** are stored in the repo or in the Settings UI.
- Screenshots are JPEG in memory and sent only to the linked provider you chose. They are not written to disk.
- `config.json` and `subscriptions.json` are gitignored.
- The overlay can be hidden from *other apps’* screen capture. That is a Windows window flag, not a guarantee against every recording method.

If you ever pasted tokens into a file, rotate them at the provider (Claude / ChatGPT / Grok) before publishing anything.

See [SECURITY.md](SECURITY.md).

---

## Keywords

`AI interview assistant` · `coding interview copilot` · `live transcription overlay` · `Zoom interview AI` · `Google Meet interview helper` · `Microsoft Teams stealth overlay` · `Whisper speech to text` · `Claude Code interview` · `ChatGPT Codex interview` · `Grok interview assistant` · `LeetCode screen capture solver` · `Urdu English interview STT` · `PyQt6 desktop overlay` · `WASAPI loopback transcription`

---

## Roadmap

- [ ] macOS / Linux capture-exclusion equivalents
- [ ] Optional GPU Whisper when CUDA is correctly installed
- [ ] Per-monitor capture instead of a stitched desktop
- [ ] Offline / local LLM fallback

---

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md). Issues and PRs that improve latency, STT accuracy, or stealth reliability are especially welcome.

---

## License

[MIT](LICENSE)

---

## Disclaimer

This software is provided for **education, practice, and personal productivity**. Employers and platforms may prohibit unauthorized assistance during interviews. Do not use it in a way that breaks the rules of a process you agreed to. The authors are not responsible for hiring outcomes or policy violations.
