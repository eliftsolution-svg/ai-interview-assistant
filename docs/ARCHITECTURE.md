# Architecture

This document describes how the **AI Interview Assistant** desktop overlay works: live speaker transcription, linked-subscription answers, one-click screen capture, and hiding the window from meeting screen share.

## Goals

1. Always-on-top overlay on **Windows 10/11** during Zoom, Google Meet, Microsoft Teams, or Webex.
2. Transcribe **interviewer audio from speakers/headphones** (WASAPI loopback). Do not use the microphone.
3. Answer from **existing paid subscriptions** (Claude, ChatGPT, Gemini, Grok). No API-key fields in the UI.
4. Start answering ~**1 second after the interviewer stops**, with a unique spoken stall line while the model thinks, then stream the real answer word by word.
5. Optional **one-shot screen capture**: only when the user clicks **Capture screen**. The model then answers whatever question or coding problem is in that screenshot.
6. Optionally exclude the overlay from OS capture so it does not appear in screen share.

## Runtime flow

```mermaid
flowchart TD
    A[python run.py] --> B[PyQt6 overlay]
    B --> C{Listen}
    C -->|WASAPI loopback| D[faster-whisper STT]
    D -->|partials every ~0.45s| E[Live line]
    D -->|1s silence| F[Prefetch + stall line]
    F --> G[Linked LLM stream]
    G --> H[Typewriter in answer box]
    B --> I{Capture screen}
    I -->|hide overlay ~90ms| J[JPEG of all monitors]
    J --> K[Vision: Claude / Grok / ChatGPT]
    K --> H
```

## Modules

| File | Role |
| --- | --- |
| `run.py` | Dependency check and GUI entry |
| `main_gui.py` | Overlay UI, stealth, typewriter, capture button, subscription linking |
| `audio_transcriber.py` | PyAudioWPatch WASAPI loopback + faster-whisper |
| `llm_assistant.py` | Streaming Claude / Grok HTTP / ChatGPT / Gemini CLI |
| `subscription_auth.py` | Detect CLIs, OAuth tokens, `subscriptions.json` |
| `screen_stealth.py` | `SetWindowDisplayAffinity(WDA_EXCLUDEFROMCAPTURE)` |
| `screen_capture.py` | In-memory multi-monitor JPEG via `QScreen.grabWindow` |
| `bridge_line.py` | Instant unique stall sentences from question topic |
| `cv_parser.py` | PDF / DOCX / TXT resume text |
| `config.py` | Load/save config; strip legacy API-key fields |

## Audio / speech-to-text

- Source: WASAPI **loopback** (what the interviewer sounds like through speakers or a headset).
- Silence end: **1.0 s**. Prefetch LLM after **0.25 s** of pause so first tokens arrive sooner.
- Partials: last **6 s** window, about every **0.45 s**. The GUI does not auto-answer while they are still speaking.
- On silence: answer from the **last live partial**. Do not re-run Whisper on the full clip.
- Model: `faster-whisper` `base`, **CPU int8** by default (CUDA is optional and skipped if cublas is missing).
- Languages: English and Urdu (and mixed).

## Answers / LLMs

- **Claude**: Anthropic OAuth via Claude Code; stream Haiku-class models first for latency.
- **Grok**: HTTP stream to `https://cli-chat-proxy.grok.com/v1/chat/completions` using the Grok CLI session token (`entry["key"]` in `~/.grok/auth.json` or `$GROK_HOME/auth.json`). On Windows the app also looks under `%USERPROFILE%\.grok\bin` even when that folder is not on PATH. Expired OAuth tokens are refreshed via `https://auth.x.ai/oauth2/token`. Do **not** use `grok -p` for live Q&A (that path is a full coding agent and dumps after many seconds).
- **ChatGPT**: Codex / ChatGPT access token through the OpenAI SDK; CLI fallback for text-only.
- **Gemini**: Gemini CLI prompt (text only; no screenshot vision in this app).

Grok 4.6 may spend a few seconds on reasoning before the first token. The stall line covers that gap.

System prompts tell the model the candidate already said a stall sentence: do not greet or stall again.

## Typewriter and stall line

- Answer box is **plain text**.
- Do not invent spaces between subword tokens (`R` + `ugged` → `Rugged`).
- Only split a chunk if it already contains whitespace.
- Stall: `spoken_bridge(question)` is shown immediately. The streamed answer follows after a blank line.

## Screen capture

- Not a live capture stream. **Button only**.
- Sequence: disable button → hide overlay → ~90 ms → grab all monitors → show overlay → re-apply stealth → send JPEG to `generate_answer_async`.
- Vision content: Claude image blocks or OpenAI `image_url` data URLs.
- Gemini (and Grok CLI text fallback) reject images; the UI blocks Gemini for capture.

## Stealth

Windows `SetWindowDisplayAffinity(hwnd, WDA_EXCLUDEFROMCAPTURE)` (Win10 2004+ / Win11) omits the window from most screen and window captures. After hide/show, stealth is applied again so the overlay does not appear in a share.

This is not a guarantee against every recording method. Uncheck **Hide from share** if you need to demo the app on a call.

## Secrets

Never commit:

- `config.json` (local preferences)
- `subscriptions.json` (OAuth tokens)
- `~/.claude`, `~/.codex`, `~/.grok/auth.json`

Use `config.example.json` and `subscriptions.example.json` in git.
