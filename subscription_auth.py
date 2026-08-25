"""Link ChatGPT / Claude / Gemini / Grok subscriptions — no API keys."""
import json
import os
import shutil
import subprocess
import sys
import time
import webbrowser
from dataclasses import dataclass
from typing import Callable, Optional

CREATE_NO_WINDOW = 0x08000000

HOME = os.path.expanduser("~")
APP_DIR = os.path.dirname(os.path.abspath(__file__))
SUBSCRIPTIONS_FILE = os.path.join(APP_DIR, "subscriptions.json")

CLAUDE_CLIENT_ID = "9d1c250a-e61b-44d9-88ed-5944d1962f5e"
CLAUDE_TOKEN_URLS = (
    "https://platform.claude.com/v1/oauth/token",
    "https://console.anthropic.com/v1/oauth/token",
)

DOWNLOAD_URLS = {
    "claude": "https://code.claude.com/docs/en/quickstart",
    "chatgpt": "https://github.com/openai/codex",
    "gemini": "https://github.com/google-gemini/gemini-cli",
    "grok": "https://grok.x.ai",
}

LOGIN_URLS = {
    "claude": "https://claude.ai/login",
    "chatgpt": "https://chatgpt.com",
    "gemini": "https://gemini.google.com",
    "grok": "https://grok.x.ai",
}


@dataclass
class ProviderStatus:
    id: str
    name: str
    linked: bool
    detail: str = ""
    source: str = ""  # "cli" | "app" | ""
    email: str = ""
    plan: str = ""
    cli_found: bool = False


def _read_json(path: str) -> Optional[dict]:
    try:
        if os.path.isfile(path):
            with open(path, "r", encoding="utf-8") as f:
                return json.load(f)
    except Exception:
        return None
    return None


def _write_json(path: str, data: dict) -> None:
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)


def load_app_subscriptions() -> dict:
    data = _read_json(SUBSCRIPTIONS_FILE)
    if not isinstance(data, dict):
        return {"providers": {}}
    data.setdefault("providers", {})
    return data


def save_app_subscriptions(data: dict) -> None:
    _write_json(SUBSCRIPTIONS_FILE, data)


def _which(cmd: str) -> Optional[str]:
    found = shutil.which(cmd)
    if found:
        root, ext = os.path.splitext(found)
        if ext.lower() == ".ps1":
            for alt_ext in (".cmd", ".exe", ".bat"):
                alt = root + alt_ext
                if os.path.isfile(alt):
                    return alt
        return found
    extra_dirs = [
        os.path.join(HOME, ".local", "bin"),
        os.path.join(HOME, ".grok", "bin"),
        os.path.join(os.environ.get("LOCALAPPDATA", ""), "Microsoft", "WinGet", "Links"),
        os.path.join(os.environ.get("LOCALAPPDATA", ""), "Programs", "claude"),
        os.path.join(os.environ.get("LOCALAPPDATA", ""), "Programs", "Codex"),
        os.path.join(os.environ.get("LOCALAPPDATA", ""), "Programs", "codex"),
        os.path.join(HOME, "AppData", "Roaming", "npm"),
        os.path.join(HOME, "scoop", "shims"),
    ]
    names = [f"{cmd}.exe", f"{cmd}.cmd", cmd, f"{cmd}.bat"]
    for folder in extra_dirs:
        if not folder or not os.path.isdir(folder):
            continue
        for name in names:
            path = os.path.join(folder, name)
            if os.path.isfile(path):
                return path
    return None


def _claude_cred_path() -> str:
    override = os.environ.get("CLAUDE_CONFIG_DIR")
    base = override if override else os.path.join(HOME, ".claude")
    return os.path.join(base, ".credentials.json")


def _codex_auth_path() -> str:
    home = os.environ.get("CODEX_HOME") or os.environ.get("CODEX_DIR") or os.path.join(HOME, ".codex")
    return os.path.join(home, "auth.json")


def _gemini_cred_path() -> str:
    return os.path.join(HOME, ".gemini", "oauth_creds.json")


GROK_CHAT_BASE = "https://cli-chat-proxy.grok.com/v1"
GROK_API_BASE = "https://api.x.ai/v1"
GROK_FAST_MODELS = ("grok-4.6", "grok-4.5")


def _grok_cred_paths() -> list:
    return [
        os.path.join(HOME, ".grok", "auth.json"),
        os.path.join(HOME, ".grok", "credentials.json"),
        os.path.join(HOME, ".xai", "credentials.json"),
    ]


def _first_token_string(obj) -> str:
    """Pull a Grok session token. Super Plus CLI stores it as entry['key'], not access_token."""
    if isinstance(obj, list):
        for item in obj:
            found = _first_token_string(item)
            if found:
                return found
        return ""
    if not isinstance(obj, dict):
        return ""

    def _usable(val: object) -> str:
        if not isinstance(val, str):
            return ""
        val = val.strip()
        if len(val) < 24 or val.startswith("{") or val.startswith("http"):
            return ""
        return val

    best = ""
    best_exp = ""
    # URL-keyed OIDC entries: {"https://auth.x.ai::client": {"key": "...", "expires_at": "..."}}
    for val in obj.values():
        if not isinstance(val, dict):
            continue
        token = _usable(val.get("key") or val.get("access_token") or val.get("accessToken"))
        if not token:
            continue
        exp = str(val.get("expires_at") or val.get("expiresAt") or "")
        if not best or (exp and exp > best_exp):
            best, best_exp = token, exp

    if best:
        return best

    for key in (
        "access_token",
        "accessToken",
        "session_token",
        "sessionToken",
        "api_key",
        "apiKey",
        "XAI_API_KEY",
        "key",
        "token",
    ):
        if key == "refresh_token":
            continue
        token = _usable(obj.get(key))
        if token:
            return token

    for nest in ("tokens", "oauth", "session", "grok", "xai", "auth", "data", "credentials"):
        found = _first_token_string(obj.get(nest))
        if found:
            return found
    # Last pass: any nested dict
    for val in obj.values():
        if isinstance(val, (dict, list)):
            found = _first_token_string(val)
            if found:
                return found
    return ""


def _claude_oauth_from_file(path: str) -> Optional[dict]:
    data = _read_json(path)
    if not data:
        return None
    oauth = data.get("claudeAiOauth") or data.get("oauth") or {}
    token = oauth.get("accessToken") or oauth.get("access_token") or ""
    if token:
        return oauth
    return None


def read_claude_oauth() -> Optional[dict]:
    app = load_app_subscriptions().get("providers", {}).get("claude", {})
    if app.get("accessToken") or app.get("access_token"):
        return app
    return _claude_oauth_from_file(_claude_cred_path())


def read_chatgpt_auth() -> Optional[dict]:
    app = load_app_subscriptions().get("providers", {}).get("chatgpt", {})
    if app.get("access_token") or app.get("tokens"):
        return app
    return _read_json(_codex_auth_path())


def read_gemini_oauth() -> Optional[dict]:
    app = load_app_subscriptions().get("providers", {}).get("gemini", {})
    if app.get("access_token") or app.get("token"):
        return app
    return _read_json(_gemini_cred_path())


def read_grok_auth() -> Optional[dict]:
    app = load_app_subscriptions().get("providers", {}).get("grok", {})
    if app.get("access_token") or app.get("api_key"):
        return app
    for path in _grok_cred_paths():
        data = _read_json(path)
        if data:
            return data
    return None


def _chatgpt_token(auth: Optional[dict]) -> str:
    if not auth:
        return ""
    tokens = auth.get("tokens") or {}
    return (
        tokens.get("access_token")
        or auth.get("access_token")
        or auth.get("OPENAI_API_KEY")
        or ""
    )


def refresh_claude_token() -> Optional[str]:
    """Refresh Claude Pro/Max OAuth if the access token is expired."""
    oauth = read_claude_oauth()
    if not oauth:
        return None
    access = oauth.get("accessToken") or oauth.get("access_token") or ""
    refresh = oauth.get("refreshToken") or oauth.get("refresh_token") or ""
    expires_at = oauth.get("expiresAt") or oauth.get("expires_at") or 0

    now_ms = int(time.time() * 1000)
    still_valid = access and (not expires_at or now_ms < int(expires_at) - 60_000)
    if still_valid:
        return access
    if not refresh:
        return access or None

    import requests

    body = {
        "grant_type": "refresh_token",
        "client_id": CLAUDE_CLIENT_ID,
        "refresh_token": refresh,
    }
    for url in CLAUDE_TOKEN_URLS:
        try:
            resp = requests.post(url, json=body, timeout=20)
            if resp.status_code != 200:
                continue
            payload = resp.json()
            new_access = payload.get("access_token") or ""
            if not new_access:
                continue
            new_refresh = payload.get("refresh_token") or refresh
            expires_in = int(payload.get("expires_in") or 3600)
            updated = {
                "accessToken": new_access,
                "refreshToken": new_refresh,
                "expiresAt": int(time.time() * 1000) + expires_in * 1000,
                "subscriptionType": oauth.get("subscriptionType") or oauth.get("subscription_type") or "",
            }
            _store_provider_tokens("claude", updated)
            # Keep Claude Code CLI in sync if that is where we loaded from
            cred_path = _claude_cred_path()
            existing = _read_json(cred_path) or {}
            if existing.get("claudeAiOauth"):
                existing["claudeAiOauth"].update(updated)
                _write_json(cred_path, existing)
            return new_access
        except Exception:
            continue
    return access or None


def _store_provider_tokens(provider: str, tokens: dict) -> None:
    data = load_app_subscriptions()
    data["providers"][provider] = tokens
    save_app_subscriptions(data)


def unlink_provider(provider: str) -> None:
    """Unlink from this app only. Does not log you out of Claude Code / Codex / Gemini CLI."""
    data = load_app_subscriptions()
    data.get("providers", {}).pop(provider, None)
    save_app_subscriptions(data)


def get_provider_status(provider: str) -> ProviderStatus:
    names = {
        "claude": "Claude Pro / Max",
        "chatgpt": "ChatGPT Plus / Pro",
        "gemini": "Gemini (Google)",
        "grok": "Grok (xAI)",
    }
    status = ProviderStatus(
        id=provider,
        name=names.get(provider, provider.title()),
        linked=False,
        cli_found=bool(_which(_cli_name(provider))),
    )

    if provider == "claude":
        oauth = read_claude_oauth()
        if oauth and (oauth.get("accessToken") or oauth.get("access_token")):
            plan = oauth.get("subscriptionType") or oauth.get("rateLimitTier") or "Claude subscription"
            status.linked = True
            status.plan = str(plan)
            status.detail = f"Linked · {plan}"
            status.source = "app" if load_app_subscriptions().get("providers", {}).get("claude") else "cli"
        else:
            status.detail = "Not linked — Connect uses your claude.ai subscription"
        return status

    if provider == "chatgpt":
        auth = read_chatgpt_auth()
        token = _chatgpt_token(auth)
        if auth and (token or auth.get("auth_mode") == "chatgpt"):
            status.linked = True
            account = (auth.get("tokens") or {}).get("account_id") or ""
            status.detail = "Linked · ChatGPT subscription" + (f" ({account[:12]}…)" if account else "")
            status.source = "app" if load_app_subscriptions().get("providers", {}).get("chatgpt") else "cli"
        else:
            status.detail = "Not linked — Connect uses your ChatGPT subscription"
        return status

    if provider == "gemini":
        oauth = read_gemini_oauth()
        if oauth and (oauth.get("access_token") or oauth.get("token") or oauth.get("expiry")):
            status.linked = True
            email = oauth.get("email") or ""
            status.email = email
            status.detail = "Linked · Google account" + (f" ({email})" if email else "")
            status.source = "app" if load_app_subscriptions().get("providers", {}).get("gemini") else "cli"
        else:
            status.detail = "Not linked — Connect uses your Google / Gemini subscription"
        return status

    if provider == "grok":
        auth = read_grok_auth()
        if auth:
            status.linked = True
            status.detail = "Linked · Grok Super Plus"
            status.source = "app" if load_app_subscriptions().get("providers", {}).get("grok") else "cli"
        else:
            status.detail = "Not linked — Connect uses your Grok / X subscription"
        return status

    return status


def list_provider_statuses() -> list:
    return [get_provider_status(p) for p in ("claude", "chatgpt", "gemini", "grok")]


def any_subscription_linked() -> bool:
    return any(s.linked for s in list_provider_statuses())


def cli_available(provider: str) -> bool:
    return bool(_which(_cli_name(provider)))


def _cli_name(provider: str) -> str:
    return {"claude": "claude", "chatgpt": "codex", "gemini": "gemini", "grok": "grok"}[provider]


def _login_args(provider: str) -> list:
    if provider == "claude":
        return ["claude", "auth", "login"]
    if provider == "chatgpt":
        return ["codex", "login"]
    if provider == "gemini":
        return ["gemini"]
    if provider == "grok":
        return ["grok", "login"]
    return []


def start_link_flow(provider: str, on_status: Optional[Callable[[str], None]] = None) -> str:
    """Open the official subscription login. Returns a short status message."""
    def _say(msg: str):
        if on_status:
            on_status(msg)

    cli = _which(_cli_name(provider))
    webbrowser.open(LOGIN_URLS[provider])

    if cli:
        args = _login_args(provider)
        _say(f"Opening {get_provider_status(provider).name} login in your browser…")
        try:
            kwargs = {}
            if sys.platform == "win32":
                # No black console popup during a meeting; the browser is the login UI.
                kwargs["creationflags"] = CREATE_NO_WINDOW
            subprocess.Popen(args, **kwargs)
            return (
                f"Finish signing in with your {get_provider_status(provider).name} subscription "
                f"in the browser / CLI window, then click Refresh."
            )
        except Exception as e:
            return f"Could not launch {_cli_name(provider)}: {e}. Install the official app, sign in, then Refresh."

    webbrowser.open(DOWNLOAD_URLS[provider])
    names = {
        "claude": "Claude Code",
        "chatgpt": "OpenAI Codex (ChatGPT)",
        "gemini": "Gemini CLI",
        "grok": "Grok",
    }
    return (
        f"{names[provider]} is not installed. A download page was opened. "
        f"Install it, sign in with your paid subscription (not an API key), then click Refresh."
    )


def wait_until_linked(provider: str, timeout_sec: int = 180, poll_sec: float = 2.0) -> bool:
    deadline = time.time() + timeout_sec
    while time.time() < deadline:
        if get_provider_status(provider).linked:
            return True
        time.sleep(poll_sec)
    return get_provider_status(provider).linked


def get_claude_access_token() -> Optional[str]:
    return refresh_claude_token()


def get_chatgpt_access_token() -> Optional[str]:
    return _chatgpt_token(read_chatgpt_auth()) or None


def get_grok_access_token() -> Optional[str]:
    env = (os.environ.get("XAI_API_KEY") or os.environ.get("GROK_API_KEY") or "").strip()
    if env:
        return env
    token = _first_token_string(read_grok_auth() or {})
    return token or None


def grok_chat_base_url(token: Optional[str] = None) -> str:
    """Super Plus / grok login uses the CLI chat proxy; xai- keys use api.x.ai."""
    t = token or ""
    if t.startswith("xai-"):
        return GROK_API_BASE
    return GROK_CHAT_BASE


def grok_cli_headers(model: str) -> dict:
    """cli-chat-proxy requires these so Super Plus session tokens are accepted."""
    return {
        "X-XAI-Token-Auth": "xai-grok-cli",
        "x-grok-model-override": model or "grok-4.6",
        "x-grok-client-version": "1.0.5",
        "x-grok-reasoning-effort": "low",
    }


def _grok_fast_cwd() -> str:
    base = os.environ.get("LOCALAPPDATA") or os.environ.get("TEMP") or os.path.join(HOME, "AppData", "Local")
    path = os.path.join(base, "AIInterviewGrokFast")
    os.makedirs(path, exist_ok=True)
    return path


def _grok_fast_cli_args(prompt: str, stream: bool) -> list:
    """Grok Build agent is slow. Force a 1-turn, no-tools, low-effort reply."""
    grok = _which("grok") or "grok"
    args = [
        grok, "-p", prompt,
        "-m", "grok-4.6",
        "--effort", "low",
        "--max-turns", "1",
        "--no-subagents",
        "--no-plan",
        "--disable-web-search",
        "--no-auto-update",
        "--yolo",
        "--cwd", _grok_fast_cwd(),
        "--system-prompt-override", "Instant interview copilot. Reply briefly. Do not use tools.",
        "--output-format", "streaming-json" if stream else "json",
    ]
    return args


def _grok_text_from_cli_event(event: dict) -> str:
    t = event.get("type")
    if t == "text":
        return event.get("data") or ""
    if t == "content_block_delta":
        delta = event.get("delta") or {}
        if delta.get("type") == "text_delta":
            return delta.get("text") or ""
    if t == "assistant":
        msg = event.get("message") or {}
        chunks = []
        for block in msg.get("content") or []:
            if isinstance(block, dict) and block.get("type") == "text":
                chunks.append(block.get("text") or "")
        return "".join(chunks)
    return ""


def stream_grok_cli(prompt: str, on_token: Callable[[str], None], timeout: int = 45) -> str:
    """Stream Grok CLI NDJSON so the first words appear before the agent finishes."""
    args = _grok_fast_cli_args(prompt, stream=True)
    if not _which("grok") and not os.path.isfile(args[0]):
        raise RuntimeError("Grok CLI not found. Connect your Grok Super Plus subscription in Settings.")
    kwargs = {
        "stdout": subprocess.PIPE,
        "stderr": subprocess.PIPE,
        "text": True,
        "encoding": "utf-8",
        "errors": "replace",
        "bufsize": 1,
    }
    if sys.platform == "win32":
        kwargs["creationflags"] = CREATE_NO_WINDOW
    proc = subprocess.Popen(args, **kwargs)
    full = []
    err_bits = []
    try:
        deadline = time.time() + timeout
        assert proc.stdout is not None
        while True:
            if time.time() > deadline:
                proc.kill()
                raise RuntimeError("Grok CLI timed out.")
            line = proc.stdout.readline()
            if not line:
                break
            line = line.strip()
            if not line:
                continue
            try:
                event = json.loads(line)
            except json.JSONDecodeError:
                continue
            if not isinstance(event, dict):
                continue
            if event.get("type") == "error":
                raise RuntimeError(event.get("message") or "Grok stream error")
            text = _grok_text_from_cli_event(event)
            if text:
                full.append(text)
                on_token(text)
            if event.get("type") in ("end", "result"):
                result = event.get("result") or event.get("data") or ""
                if isinstance(result, str) and result and "".join(full) != result:
                    extra = result[len("".join(full)):] if result.startswith("".join(full)) else ""
                    if extra:
                        full.append(extra)
                        on_token(extra)
                break
        rc = proc.wait(timeout=8)
        if proc.stderr:
            err_bits.append(proc.stderr.read() or "")
        out = "".join(full).strip()
        if not out and rc != 0:
            raise RuntimeError((err_bits[0] if err_bits else "") or f"grok exited {rc}")
        return out
    finally:
        if proc.poll() is None:
            proc.kill()


def run_cli_prompt(provider: str, prompt: str, timeout: int = 120) -> str:
    """Ask the officially logged-in CLI. No console window (meeting-safe)."""
    if provider == "claude":
        args = ["claude", "-p", prompt, "--output-format", "text"]
    elif provider == "chatgpt":
        args = ["codex", "exec", "--skip-git-repo-check", "--color", "never", prompt]
    elif provider == "gemini":
        args = ["gemini", "-p", prompt]
    elif provider == "grok":
        args = _grok_fast_cli_args(prompt, stream=False)
    else:
        raise RuntimeError(f"Unknown provider: {provider}")

    if not _which(args[0]):
        raise RuntimeError(
            f"{args[0]} CLI not found. Connect your {provider} subscription in Settings."
        )

    kwargs = {
        "capture_output": True,
        "text": True,
        "timeout": timeout,
        "encoding": "utf-8",
        "errors": "replace",
    }
    if sys.platform == "win32":
        kwargs["creationflags"] = CREATE_NO_WINDOW

    proc = subprocess.run(args, **kwargs)
    out = (proc.stdout or "").strip()
    err = (proc.stderr or "").strip()
    if proc.returncode != 0 and not out:
        raise RuntimeError(err or f"{args[0]} exited with code {proc.returncode}")
    if provider == "grok" and out.startswith("{"):
        try:
            data = json.loads(out)
            parsed = (data.get("text") or data.get("result") or "").strip()
            if parsed:
                out = parsed
        except json.JSONDecodeError:
            pass
    return out or err
