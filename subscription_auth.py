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
    # Grok CLI opens its own OAuth URL; this is only a fallback when CLI is missing.
    "grok": "https://accounts.x.ai/sign-in",
}

GROK_TOKEN_URL = "https://auth.x.ai/oauth2/token"
GROK_CHAT_BASE = "https://cli-chat-proxy.grok.com/v1"
GROK_API_BASE = "https://api.x.ai/v1"
GROK_FAST_MODELS = ("grok-4.6", "grok-4.5")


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


def _grok_home() -> str:
    return os.environ.get("GROK_HOME") or os.path.join(HOME, ".grok")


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
    localapp = os.environ.get("LOCALAPPDATA") or os.path.join(HOME, "AppData", "Local")
    extra_dirs = [
        os.path.join(HOME, ".local", "bin"),
        os.path.join(_grok_home(), "bin"),
        os.path.join(HOME, ".grok", "bin"),
        os.path.join(localapp, "Microsoft", "WinGet", "Links"),
        os.path.join(localapp, "Programs", "claude"),
        os.path.join(localapp, "Programs", "Codex"),
        os.path.join(localapp, "Programs", "codex"),
        os.path.join(localapp, "Programs", "grok"),
        os.path.join(localapp, "grok"),
        os.path.join(HOME, "AppData", "Roaming", "npm"),
        os.path.join(HOME, "scoop", "shims"),
        os.path.join(HOME, "AppData", "Local", "Microsoft", "WindowsApps"),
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


def _grok_cred_paths() -> list:
    homes = []
    for candidate in (_grok_home(), os.path.join(HOME, ".grok"), os.path.join(HOME, ".xai")):
        if candidate and candidate not in homes:
            homes.append(candidate)
    paths = []
    for base in homes:
        for name in ("auth.json", "credentials.json"):
            path = os.path.join(base, name)
            if path not in paths:
                paths.append(path)
    return paths


def _first_token_string(obj) -> str:
    """Pull a Grok session token. Super Plus CLI stores it as entry['key'], not access_token."""
    entry = _best_grok_entry(obj if isinstance(obj, dict) else {})
    if entry:
        token = _usable_token(entry[1].get("key") or entry[1].get("access_token") or entry[1].get("accessToken"))
        if token:
            return token
    if isinstance(obj, list):
        for item in obj:
            found = _first_token_string(item)
            if found:
                return found
        return ""
    if not isinstance(obj, dict):
        return ""

    best = ""
    best_exp = ""
    # URL-keyed OIDC entries: {"https://auth.x.ai::client": {"key": "...", "expires_at": "..."}}
    for val in obj.values():
        if not isinstance(val, dict):
            continue
        token = _usable_token(val.get("key") or val.get("access_token") or val.get("accessToken"))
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
        token = _usable_token(obj.get(key))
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


def _usable_token(val: object) -> str:
    if not isinstance(val, str):
        return ""
    val = val.strip()
    if len(val) < 24 or val.startswith("{") or val.startswith("http"):
        return ""
    return val


def _best_grok_entry(auth: Optional[dict]) -> Optional[tuple]:
    """Return (entry_key, entry_dict) for the best Grok CLI session credential."""
    if not isinstance(auth, dict) or not auth:
        return None
    # App-copied flat tokens
    flat_token = _usable_token(
        auth.get("key")
        or auth.get("access_token")
        or auth.get("accessToken")
        or auth.get("api_key")
        or auth.get("apiKey")
    )
    if flat_token and not any(isinstance(v, dict) for v in auth.values()):
        return ("", auth)

    best_key = ""
    best_entry = None
    best_exp = ""
    for key, val in auth.items():
        if not isinstance(val, dict):
            continue
        if key == "xai::api_key" and best_entry is not None:
            # Prefer OAuth session tokens over plain API-key scope when both exist
            continue
        token = _usable_token(val.get("key") or val.get("access_token") or val.get("accessToken"))
        if not token:
            continue
        exp = str(val.get("expires_at") or val.get("expiresAt") or "")
        if best_entry is None or (exp and exp > best_exp) or (
            not best_exp and key != "xai::api_key" and best_key == "xai::api_key"
        ):
            best_key, best_entry, best_exp = str(key), val, exp
    if best_entry is None:
        return None
    return (best_key, best_entry)


def _grok_client_id(entry_key: str, entry: dict) -> str:
    if entry.get("oidc_client_id"):
        return str(entry["oidc_client_id"])
    if "::" in (entry_key or ""):
        return entry_key.split("::", 1)[1]
    return ""


def _write_grok_auth_file(path: str, entry_key: str, entry: dict) -> None:
    existing = _read_json(path) or {}
    if not isinstance(existing, dict):
        existing = {}
    if entry_key:
        existing[entry_key] = entry
    else:
        existing.update(entry)
    _write_json(path, existing)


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
    # Prefer the live Grok CLI credential file — the CLI refreshes it in place.
    for path in _grok_cred_paths():
        data = _read_json(path)
        if isinstance(data, dict) and (_best_grok_entry(data) or _first_token_string(data)):
            return data
    app = load_app_subscriptions().get("providers", {}).get("grok", {})
    if isinstance(app, dict) and (
        _usable_token(app.get("access_token") or app.get("api_key") or app.get("key") or "")
        or _best_grok_entry(app)
    ):
        return app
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
        token = get_grok_access_token(refresh=False)
        if token:
            status.linked = True
            status.detail = "Linked · Grok Super Plus"
            status.source = "app" if load_app_subscriptions().get("providers", {}).get("grok") else "cli"
            if not status.cli_found:
                status.detail += " (CLI not on PATH — HTTP session still works)"
        else:
            if status.cli_found:
                status.detail = "Grok CLI found — click Connect and finish browser sign-in"
            else:
                status.detail = (
                    "Not linked — install Grok CLI (%USERPROFILE%\\.grok\\bin), "
                    "sign in with SuperGrok, then Connect"
                )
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


def _login_args(provider: str, cli_path: Optional[str] = None) -> list:
    exe = cli_path or _cli_name(provider)
    if provider == "claude":
        return [exe, "auth", "login"]
    if provider == "chatgpt":
        return [exe, "login"]
    if provider == "gemini":
        return [exe]
    if provider == "grok":
        # Explicit oauth so browser/loopback flow is used (not an interactive TUI).
        return [exe, "login", "--oauth"]
    return [exe]


def start_link_flow(provider: str, on_status: Optional[Callable[[str], None]] = None) -> str:
    """Open the official subscription login. Returns a short status message."""
    def _say(msg: str):
        if on_status:
            on_status(msg)

    cli = _which(_cli_name(provider))
    display = get_provider_status(provider).name

    if cli:
        args = _login_args(provider, cli_path=cli)
        _say(f"Opening {display} login…")
        try:
            kwargs = {}
            # Login is intentional (Settings). Keep a console so OAuth / device
            # code prompts are visible — CREATE_NO_WINDOW breaks Grok Connect.
            env = os.environ.copy()
            cli_dir = os.path.dirname(cli)
            path_parts = [p for p in env.get("PATH", "").split(os.pathsep) if p]
            for extra in (cli_dir, os.path.join(_grok_home(), "bin"), os.path.join(HOME, ".grok", "bin")):
                if extra and extra not in path_parts and os.path.isdir(extra):
                    path_parts.insert(0, extra)
            env["PATH"] = os.pathsep.join(path_parts)
            kwargs["env"] = env
            subprocess.Popen(args, **kwargs)
            # Snapshot mtime so wait_until_linked can detect a fresh login write.
            return (
                f"Finish signing in with your {display} subscription "
                f"in the browser / CLI window, then click Refresh."
            )
        except Exception as e:
            return (
                f"Could not launch {cli}: {e}. "
                f"Install the official app, sign in, then Refresh."
            )

    webbrowser.open(DOWNLOAD_URLS[provider])
    if provider != "grok":
        webbrowser.open(LOGIN_URLS[provider])
    names = {
        "claude": "Claude Code",
        "chatgpt": "OpenAI Codex (ChatGPT)",
        "gemini": "Gemini CLI",
        "grok": "Grok CLI",
    }
    install_hint = ""
    if provider == "grok":
        install_hint = (
            " On Windows: curl -fsSL https://x.ai/cli/install.sh | bash "
            "(Git Bash), then add %USERPROFILE%\\.grok\\bin to PATH."
        )
    return (
        f"{names[provider]} is not installed. A download page was opened. "
        f"Install it, sign in with your paid subscription (not an API key), then click Refresh."
        f"{install_hint}"
    )


def wait_until_linked(provider: str, timeout_sec: int = 180, poll_sec: float = 2.0) -> bool:
    deadline = time.time() + timeout_sec
    while time.time() < deadline:
        if get_provider_status(provider).linked:
            if provider == "grok":
                sync_grok_link_to_app()
            return True
        time.sleep(poll_sec)
    linked = get_provider_status(provider).linked
    if linked and provider == "grok":
        sync_grok_link_to_app()
    return linked


def get_claude_access_token() -> Optional[str]:
    return refresh_claude_token()


def get_chatgpt_access_token() -> Optional[str]:
    return _chatgpt_token(read_chatgpt_auth()) or None


def refresh_grok_token(force: bool = False) -> Optional[str]:
    """Refresh Grok Super Plus OAuth via auth.x.ai when a refresh_token is available."""
    env = (os.environ.get("XAI_API_KEY") or os.environ.get("GROK_API_KEY") or "").strip()
    if env and env.startswith("xai-") and not force:
        return env

    # Prefer live CLI auth.json over a stale copy in subscriptions.json
    auth_path = None
    auth = None
    for path in _grok_cred_paths():
        data = _read_json(path)
        if isinstance(data, dict) and _best_grok_entry(data):
            auth_path, auth = path, data
            break
    if auth is None:
        app = load_app_subscriptions().get("providers", {}).get("grok", {})
        if isinstance(app, dict):
            auth = app

    entry_info = _best_grok_entry(auth or {})
    if not entry_info:
        return _usable_token(env) or None

    entry_key, entry = entry_info
    access = _usable_token(entry.get("key") or entry.get("access_token") or entry.get("accessToken"))
    refresh = entry.get("refresh_token") or entry.get("refreshToken") or ""
    client_id = _grok_client_id(entry_key, entry)
    expires_at = entry.get("expires_at") or entry.get("expiresAt") or ""

    still_valid = bool(access) and not force
    if still_valid and expires_at:
        try:
            # ISO timestamps from Grok CLI; fall back to epoch ms/s
            if isinstance(expires_at, (int, float)):
                exp_ms = int(expires_at)
                if exp_ms < 10_000_000_000:
                    exp_ms *= 1000
            else:
                from datetime import datetime, timezone
                text = str(expires_at).replace("Z", "+00:00")
                exp_ms = int(datetime.fromisoformat(text).timestamp() * 1000)
            still_valid = int(time.time() * 1000) < exp_ms - 60_000
        except Exception:
            still_valid = True

    if still_valid:
        return access
    if not refresh or not client_id:
        return access or _usable_token(env) or None

    import requests

    try:
        resp = requests.post(
            GROK_TOKEN_URL,
            data={
                "grant_type": "refresh_token",
                "refresh_token": refresh,
                "client_id": client_id,
            },
            headers={"Content-Type": "application/x-www-form-urlencoded"},
            timeout=20,
        )
        if resp.status_code != 200:
            return access or None
        payload = resp.json()
        new_access = _usable_token(payload.get("access_token") or "")
        if not new_access:
            return access or None
        new_refresh = payload.get("refresh_token") or refresh
        expires_in = payload.get("expires_in")
        updated = dict(entry)
        updated["key"] = new_access
        updated["refresh_token"] = new_refresh
        if expires_in is not None:
            from datetime import datetime, timezone, timedelta
            updated["expires_at"] = (
                datetime.now(timezone.utc) + timedelta(seconds=int(expires_in))
            ).isoformat().replace("+00:00", "Z")
        elif payload.get("expires_at"):
            updated["expires_at"] = payload["expires_at"]

        if auth_path and entry_key:
            _write_grok_auth_file(auth_path, entry_key, updated)
        _store_provider_tokens(
            "grok",
            {
                "access_token": new_access,
                "refresh_token": new_refresh,
                "expires_at": updated.get("expires_at", ""),
                "oidc_client_id": client_id,
                entry_key or "https://auth.x.ai::session": updated,
            },
        )
        return new_access
    except Exception:
        return access or None


def get_grok_access_token(refresh: bool = True) -> Optional[str]:
    env = (os.environ.get("XAI_API_KEY") or os.environ.get("GROK_API_KEY") or "").strip()
    if env:
        return env
    if refresh:
        refreshed = refresh_grok_token(force=False)
        if refreshed:
            return refreshed
    token = _first_token_string(read_grok_auth() or {})
    return token or None


def sync_grok_link_to_app() -> bool:
    """Copy a detected CLI session into subscriptions.json so Refresh stays reliable."""
    token = get_grok_access_token(refresh=True)
    if not token:
        return False
    auth = None
    for path in _grok_cred_paths():
        data = _read_json(path)
        if isinstance(data, dict) and _best_grok_entry(data):
            auth = data
            break
    entry_info = _best_grok_entry(auth or {})
    payload = {"access_token": token, "api_key": token}
    if entry_info:
        entry_key, entry = entry_info
        payload["refresh_token"] = entry.get("refresh_token") or entry.get("refreshToken") or ""
        payload["expires_at"] = entry.get("expires_at") or entry.get("expiresAt") or ""
        payload["oidc_client_id"] = _grok_client_id(entry_key, entry)
        if entry_key:
            payload[entry_key] = entry
    _store_provider_tokens("grok", payload)
    return True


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
        "x-grok-client-identifier": "xai-grok-cli",
        "x-grok-reasoning-effort": "low",
        "User-Agent": "grok-cli/1.0.5",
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
    cli = _which(_cli_name(provider))
    if not cli:
        raise RuntimeError(
            f"{_cli_name(provider)} CLI not found. Connect your {provider} subscription in Settings."
        )

    if provider == "claude":
        args = [cli, "-p", prompt, "--output-format", "text"]
    elif provider == "chatgpt":
        args = [cli, "exec", "--skip-git-repo-check", "--color", "never", prompt]
    elif provider == "gemini":
        args = [cli, "-p", prompt]
    elif provider == "grok":
        args = _grok_fast_cli_args(prompt, stream=False)
    else:
        raise RuntimeError(f"Unknown provider: {provider}")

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
