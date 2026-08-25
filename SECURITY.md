# Security Policy

## Reporting a vulnerability

If you find a way that this project leaks tokens, screenshots, or meeting audio, please **do not open a public issue**. Email the repository owner or use GitHub private vulnerability reporting if it is enabled.

## Secrets

This app stores OAuth / CLI session data locally:

- `subscriptions.json` (gitignored)
- `~/.claude`, `~/.codex`, `~/.grok/auth.json`

Never paste those files into issues, PRs, or chat. Rotate tokens at Claude, ChatGPT, Gemini, or Grok if they leak.

## Screen capture

Capture is user-initiated. JPEGs are held in memory and sent only to the active linked provider. The project must not write desktop screenshots to the git tree.

## Disclosure

Windows `WDA_EXCLUDEFROMCAPTURE` hides a window from many capture APIs. It is not a security boundary. Treat it as a UX flag, not as protection against a determined recorder.
