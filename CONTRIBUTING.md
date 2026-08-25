# Contributing

Thanks for helping improve this **AI interview assistant** overlay.

## Setup

Windows 10/11 and Python 3.10+:

```powershell
python -m venv .venv
.\.venv\Scripts\activate
pip install -r requirements.txt
python run.py
```

Do not commit `config.json`, `subscriptions.json`, `.venv`, or any CV/PDF that is not the dummy `sample_cv.txt`.

## What to work on

High-value changes:

- Faster first token from Claude / Grok / ChatGPT
- Cleaner Whisper partials (English + Urdu)
- More reliable WASAPI loopback device selection
- Screen-capture quality without writing images to disk
- Stealth after overlay hide/show (`WDA_EXCLUDEFROMCAPTURE`)

## Rules

1. No API-key fields in the UI. Subscriptions only.
2. No `QMessageBox` during a live session (status stays inside the overlay).
3. Do not add a continuous screenshot or screen-recording loop. Capture stays one-shot and user-triggered.
4. Do not call `grok -p` for live answers.
5. Keep Whisper on CPU int8 unless CUDA is proven working on the target machine.

## Pull requests

- One concern per PR.
- Describe the meeting scenario you tested (Zoom / Meet / Teams, headphones vs speakers).
- If you change GUI behavior, note whether you verified with **Hide from share** on.
