import threading
import re
from typing import Callable, Optional

import subscription_auth


CLAUDE_OAUTH_SYSTEM_PREFIX = "You are Claude Code, Anthropic's official CLI for Claude.\n"
FAST_CLAUDE_MODELS = (
    "claude-haiku-4-5-20251001",
    "claude-haiku-4-5",
    "claude-3-5-haiku-latest",
    "claude-3-5-haiku-20241022",
)
FAST_GROK_MODELS = (
    "grok-4.6",
    "grok-4.5",
)
LIVE_SYSTEM = (
    "Instant interview copilot. Reply in the interviewer's language (English, Urdu, or mixed).\n"
    "The candidate is already speaking a 1-sentence stall. Do NOT greet, stall, or say 'good question'.\n"
    "Start immediately with the real answer: 1 clear spoken sentence, then 3-6 short bullets.\n"
    "Coding: working code + O() + 2 speak-aloud bullets. No preamble. Be brief."
)
SCREEN_SYSTEM = (
    "Instant interview copilot. A screenshot of the live interview screen is attached.\n"
    "Read the on-screen question, coding problem, MCQ, diagram, or prompt and solve it.\n"
    "The candidate is already speaking a 1-sentence stall. Do NOT greet or stall.\n"
    "Start immediately with the real answer. Coding: working code + O() + 2 speak-aloud bullets.\n"
    "Reply in the interviewer's language. No preamble. Be brief."
)


def _claude_user_content(text: str, image_jpeg: Optional[bytes]):
    if not image_jpeg:
        return text
    import base64
    return [
        {
            "type": "image",
            "source": {
                "type": "base64",
                "media_type": "image/jpeg",
                "data": base64.b64encode(image_jpeg).decode("ascii"),
            },
        },
        {"type": "text", "text": text},
    ]


def _openai_user_content(text: str, image_jpeg: Optional[bytes]):
    if not image_jpeg:
        return text
    import base64
    b64 = base64.b64encode(image_jpeg).decode("ascii")
    return [
        {"type": "text", "text": text},
        {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{b64}"}},
    ]


def _is_auth_error(exc: Exception) -> bool:
    msg = str(exc).lower()
    return any(s in msg for s in ("401", "403", "unauthorized", "invalid api", "authentication"))


class LLMAssistant:
    """Generates interview answers using linked subscriptions, optimized for first-token speed."""

    def __init__(self, config: dict):
        self.config = config
        self._claude_client = None
        self._claude_token = None
        self._working_claude_model = None
        self._grok_client = None
        self._grok_http = None
        self._grok_token = None
        self._working_grok_model = None
        self._gen_id = 0
        self._client_lock = threading.Lock()

    def warm(self):
        """Open the provider connection before the first question so answers start faster."""
        try:
            provider = (self.config.get("llm_provider") or "claude").lower()
            if provider == "grok":
                self._grok_http_client(subscription_auth.get_grok_access_token())
            else:
                self._claude_client_for(subscription_auth.get_claude_access_token())
        except Exception as e:
            print(f"[LLM warm]: {e}")

    def generate_answer_async(
        self,
        cv_context: str,
        question: str,
        stream_callback: Callable[[str], None],
        complete_callback: Optional[Callable[[str], None]] = None,
        error_callback: Optional[Callable[[str], None]] = None,
        image_jpeg: Optional[bytes] = None,
    ):
        self._gen_id += 1
        gid = self._gen_id
        thread = threading.Thread(
            target=self._generate_worker,
            args=(cv_context, question, stream_callback, complete_callback, error_callback, gid, image_jpeg),
            daemon=True
        )
        thread.start()

    def _still_current(self, gid: int) -> bool:
        return gid == self._gen_id

    def _prompts(self, cv_context: str, question: str, has_image: bool = False):
        is_coding_mode = self.config.get("coding_mode", True)
        pref_lang = self.config.get("preferred_language", "Python")
        cv = (cv_context or "")[:1200]
        if has_image:
            system_prompt = SCREEN_SYSTEM
            spoken = (question or "").strip() or "(none)"
            user_content = (
                f"Language: {pref_lang}\nCV:\n{cv}\n\n"
                "Screenshot of the live interview screen is attached. "
                "Read any question, coding problem, diagram, or prompt on it and solve it.\n"
                f"Spoken context: {spoken}\n"
                f"If coding, working {pref_lang} code + O() + 2 speak-aloud bullets."
            )
            return system_prompt, user_content, True
        system_prompt = LIVE_SYSTEM
        if is_coding_mode:
            user_content = (
                f"Language: {pref_lang}\nCV:\n{cv}\n\nQ: {question}\n"
                f"Instant speak-aloud answer + {pref_lang} code if needed."
            )
        else:
            user_content = f"CV:\n{cv}\n\nQ: {question}\nInstant speak-aloud answer."
        return system_prompt, user_content, is_coding_mode

    def _generate_worker(
        self,
        cv_context: str,
        question: str,
        stream_callback: Callable[[str], None],
        complete_callback: Optional[Callable[[str], None]],
        error_callback: Optional[Callable[[str], None]],
        gid: int,
        image_jpeg: Optional[bytes] = None,
    ):
        provider = self.config.get("llm_provider", "claude").lower()
        system_prompt, user_content, is_coding = self._prompts(cv_context, question, has_image=bool(image_jpeg))
        status = subscription_auth.get_provider_status(provider)

        if not status.linked:
            if error_callback and self._still_current(gid):
                error_callback(
                    f"{status.name} is not linked. Open Settings and click Connect."
                )
            return

        def on_tok(tok: str):
            if self._still_current(gid):
                stream_callback(tok)

        def on_done(full: str):
            if complete_callback and self._still_current(gid):
                complete_callback(full)

        def on_err(err: str):
            if error_callback and self._still_current(gid):
                error_callback(err)

        try:
            if image_jpeg and provider == "gemini":
                raise RuntimeError("Screen capture needs Claude, Grok, or ChatGPT. Switch the active subscription.")
            if provider == "claude":
                self._run_claude(system_prompt, user_content, is_coding, on_tok, on_done, image_jpeg)
                return
            if provider in ("chatgpt", "openai", "codex"):
                self._run_chatgpt(system_prompt, user_content, is_coding, on_tok, on_done, image_jpeg)
                return
            if provider == "gemini":
                self._run_gemini(system_prompt, user_content, on_tok, on_done)
                return
            if provider == "grok":
                self._run_grok(system_prompt, user_content, is_coding, on_tok, on_done, image_jpeg)
                return
            raise RuntimeError(f"Unknown provider '{provider}'.")
        except Exception as e:
            print(f"[{provider} subscription error]: {e}")
            on_err(str(e))

    def _claude_client_for(self, token: Optional[str]):
        if not token:
            return None
        with self._client_lock:
            if self._claude_client is not None and self._claude_token == token:
                return self._claude_client
            import anthropic
            self._claude_client = anthropic.Anthropic(
                auth_token=token,
                default_headers={
                    "anthropic-beta": "claude-code-20250219,oauth-2025-04-20",
                    "x-app": "cli",
                },
            )
            self._claude_token = token
            return self._claude_client

    def _run_claude(self, system_prompt, user_content, is_coding, stream_callback, complete_callback, image_jpeg=None):
        token = subscription_auth.get_claude_access_token()
        client = self._claude_client_for(token)
        if not client:
            raise RuntimeError("Claude subscription is not linked.")

        models = []
        if getattr(self, "_working_claude_model", None):
            models.append(self._working_claude_model)
        for m in FAST_CLAUDE_MODELS:
            if m not in models:
                models.append(m)

        last_err = None
        for model in models[:2]:
            try:
                self._stream_claude(
                    client, model, system_prompt, user_content, is_coding, stream_callback, complete_callback, image_jpeg
                )
                self._working_claude_model = model
                return
            except Exception as e:
                last_err = e
                print(f"[Claude {model}]: {e}")
        raise last_err or RuntimeError("Claude streaming failed.")

    def _stream_claude(self, client, model, system_prompt, user_content, is_coding, stream_callback, complete_callback, image_jpeg=None):
        system = CLAUDE_OAUTH_SYSTEM_PREFIX + system_prompt
        full = ""
        stream = client.messages.create(
            model=model,
            max_tokens=700 if image_jpeg or is_coding else 220,
            system=system,
            messages=[{"role": "user", "content": _claude_user_content(user_content, image_jpeg)}],
            stream=True,
        )
        for event in stream:
            delta = getattr(event, "delta", None)
            text = getattr(delta, "text", None) if delta is not None else None
            if text:
                full += text
                stream_callback(text)
        if not full:
            raise RuntimeError(f"Empty stream from {model}")
        if complete_callback:
            complete_callback(full)

    def _run_chatgpt(self, system_prompt, user_content, is_coding, stream_callback, complete_callback, image_jpeg=None):
        token = subscription_auth.get_chatgpt_access_token()
        if token:
            try:
                from openai import OpenAI
                self._stream_openai_compat(
                    client=OpenAI(api_key=token),
                    model=self.config.get("chatgpt_model", "gpt-4o-mini") or "gpt-4o-mini",
                    system_prompt=system_prompt,
                    user_content=user_content,
                    is_coding=is_coding,
                    stream_callback=stream_callback,
                    complete_callback=complete_callback,
                    image_jpeg=image_jpeg,
                )
                return
            except Exception as e:
                print(f"[ChatGPT token fallback to Codex CLI]: {e}")
                if image_jpeg:
                    raise RuntimeError("ChatGPT vision failed. Try Claude or Grok for screen capture.") from e
        if image_jpeg:
            raise RuntimeError("Screen capture needs a vision model. Use Claude or Grok.")
        if subscription_auth.cli_available("chatgpt"):
            full = subscription_auth.run_cli_prompt(
                "chatgpt",
                f"{system_prompt}\n\n{user_content}",
            )
            self._emit_full(full, stream_callback, complete_callback)
            return
        raise RuntimeError(
            "ChatGPT is linked, but Codex is not on PATH. Switch the active subscription to Claude."
        )

    def _run_gemini(self, system_prompt, user_content, stream_callback, complete_callback):
        full = subscription_auth.run_cli_prompt(
            "gemini",
            f"{system_prompt}\n\n{user_content}",
        )
        self._emit_full(full, stream_callback, complete_callback)

    def _run_grok(self, system_prompt, user_content, is_coding, stream_callback, complete_callback, image_jpeg=None):
        token = subscription_auth.get_grok_access_token()
        models = []
        preferred = self.config.get("grok_model") or ""
        if preferred and preferred not in ("grok-2-latest", "grok-2"):
            models.append(preferred)
        if getattr(self, "_working_grok_model", None) and self._working_grok_model not in models:
            models.insert(0, self._working_grok_model)
        for m in FAST_GROK_MODELS:
            if m not in models:
                models.append(m)

        last_err = None
        refreshed = False
        if token:
            for model in models[:3]:
                try:
                    self._stream_grok_http(
                        token=token,
                        model=model,
                        system_prompt=system_prompt,
                        user_content=user_content,
                        is_coding=is_coding,
                        stream_callback=stream_callback,
                        complete_callback=complete_callback,
                        image_jpeg=image_jpeg,
                    )
                    self._working_grok_model = model
                    return
                except Exception as e:
                    last_err = e
                    print(f"[Grok {model} http]: {e}")
                    if _is_auth_error(e) and not refreshed:
                        refreshed = True
                        new_token = subscription_auth.refresh_grok_token(force=True)
                        if new_token and new_token != token:
                            token = new_token
                            self._grok_http = None
                            self._grok_token = None
                            try:
                                self._stream_grok_http(
                                    token=token,
                                    model=model,
                                    system_prompt=system_prompt,
                                    user_content=user_content,
                                    is_coding=is_coding,
                                    stream_callback=stream_callback,
                                    complete_callback=complete_callback,
                                    image_jpeg=image_jpeg,
                                )
                                self._working_grok_model = model
                                return
                            except Exception as e2:
                                last_err = e2
                                print(f"[Grok {model} http retry]: {e2}")
                        break
                    if _is_auth_error(e):
                        break

        if image_jpeg:
            raise last_err or RuntimeError("Screen capture needs Grok vision. CLI fallback cannot read images.")
        if subscription_auth.cli_available("grok"):
            prompt = f"{system_prompt}\n\n{user_content}"
            full = subscription_auth.stream_grok_cli(prompt, stream_callback)
            if complete_callback:
                complete_callback(full)
            return
        raise last_err or RuntimeError(
            "Grok Super Plus is linked, but streaming failed. Re-click Connect in Settings."
        )

    def _grok_http_client(self, token: Optional[str]):
        if not token:
            return None
        import httpx
        if self._grok_http is not None and self._grok_token == token:
            return self._grok_http
        if self._grok_http is not None:
            try:
                self._grok_http.close()
            except Exception:
                pass
        self._grok_http = httpx.Client(
            base_url=subscription_auth.grok_chat_base_url(token),
            timeout=httpx.Timeout(20.0, connect=6.0),
            headers={"Authorization": f"Bearer {token}"},
        )
        self._grok_token = token
        return self._grok_http

    def _stream_grok_http(
        self,
        token: str,
        model: str,
        system_prompt: str,
        user_content: str,
        is_coding: bool,
        stream_callback,
        complete_callback,
        image_jpeg: Optional[bytes] = None,
    ):
        import json as json_lib
        client = self._grok_http_client(token)
        if client is None:
            raise RuntimeError("Grok session token missing.")
        headers = {}
        if not str(token).startswith("xai-"):
            headers.update(subscription_auth.grok_cli_headers(model))
        payload = {
            "model": model,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": _openai_user_content(user_content, image_jpeg)},
            ],
            "stream": True,
            "max_tokens": 700 if image_jpeg or is_coding else 220,
            "reasoning_effort": "low",
        }
        full = ""
        timeout = 45.0 if image_jpeg else 20.0
        with client.stream(
            "POST",
            "/chat/completions",
            headers=headers,
            json=payload,
            timeout=timeout,
        ) as resp:
            if resp.status_code >= 400:
                err = resp.read().decode("utf-8", "replace")[:300]
                raise RuntimeError(f"HTTP {resp.status_code}: {err}")
            for line in resp.iter_lines():
                if not line:
                    continue
                if line.startswith("data:"):
                    data = line[5:].strip()
                else:
                    data = line.strip()
                if not data or data == "[DONE]":
                    continue
                try:
                    chunk = json_lib.loads(data)
                except json_lib.JSONDecodeError:
                    continue
                choices = chunk.get("choices") or []
                if not choices:
                    continue
                delta = (choices[0].get("delta") or {})
                token_text = delta.get("content") or ""
                if token_text:
                    full += token_text
                    stream_callback(token_text)
        if not full:
            raise RuntimeError(f"Empty stream from {model}")
        if complete_callback:
            complete_callback(full)

    def _stream_openai_compat(
        self,
        client,
        model: str,
        system_prompt: str,
        user_content: str,
        is_coding: bool,
        stream_callback,
        complete_callback,
        extra: Optional[dict] = None,
        image_jpeg: Optional[bytes] = None,
    ):
        extra_headers = None
        body = extra
        if extra:
            body = dict(extra)
            extra_headers = body.pop("_headers", None)
            body = body or None
        kwargs = {
            "model": model,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": _openai_user_content(user_content, image_jpeg)},
            ],
            "max_tokens": 700 if image_jpeg or is_coding else 220,
            "stream": True,
        }
        if body:
            kwargs["extra_body"] = body
        if extra_headers:
            kwargs["extra_headers"] = extra_headers
        full = ""
        response_stream = client.chat.completions.create(**kwargs)
        for chunk in response_stream:
            choices = getattr(chunk, "choices", None) or []
            if not choices:
                continue
            token = getattr(choices[0].delta, "content", None) or ""
            if token:
                full += token
                stream_callback(token)
        if not full:
            raise RuntimeError(f"Empty stream from {model}")
        if complete_callback:
            complete_callback(full)

    def _stream_openai_responses(
        self,
        client,
        model: str,
        system_prompt: str,
        user_content: str,
        is_coding: bool,
        stream_callback,
        complete_callback,
        extra_headers: Optional[dict] = None,
    ):
        full = ""
        kwargs = {
            "model": model,
            "instructions": system_prompt,
            "input": user_content,
            "max_output_tokens": 360 if is_coding else 220,
            "reasoning": {"effort": "low"},
            "stream": True,
        }
        if extra_headers:
            kwargs["extra_headers"] = extra_headers
        stream = client.responses.create(**kwargs)
        for event in stream:
            etype = getattr(event, "type", "") or ""
            if "reasoning" in etype:
                continue
            delta = getattr(event, "delta", None)
            text = ""
            if isinstance(delta, str):
                text = delta
            elif delta is not None:
                text = getattr(delta, "text", None) or ""
            if not text:
                text = getattr(event, "text", None) or ""
            if text and "text" in etype and "reasoning" not in etype:
                full += text
                stream_callback(text)
        if not full:
            raise RuntimeError(f"Empty responses stream from {model}")
        if complete_callback:
            complete_callback(full)

    def _emit_full(self, full: str, stream_callback, complete_callback):
        if not full:
            raise RuntimeError("Empty response from linked subscription.")
        parts = re.findall(r"\S+\s*", full) or [full]
        for part in parts:
            stream_callback(part)
        if complete_callback:
            complete_callback(full)
