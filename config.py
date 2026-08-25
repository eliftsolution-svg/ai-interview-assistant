import os
import json

CONFIG_FILE = os.path.join(os.path.dirname(__file__), "config.json")

DEFAULT_CONFIG = {
    "stt_provider": "auto",  # auto, gemini, local
    "llm_provider": "claude",  # claude, chatgpt, grok, gemini
    "coding_mode": True,
    "preferred_language": "Python",

    # Linked subscriptions only — never ask the user for API keys
    "claude_model": "claude-haiku-4-5-20251001",
    "chatgpt_model": "gpt-4o-mini",
    "grok_model": "grok-4.6",
    "groq_model": "llama-3.3-70b-versatile",

    "audio_source": "speaker",
    "audio_sample_rate": 16000,
    "chunk_duration_sec": 3.0,
    "always_on_top": True,
    "opacity": 0.92,
    "auto_generate_answer": True,
    "hide_from_screen_share": True,  # Overlay never appears in Zoom/Meet/Teams capture

    "system_prompt": (
        "You are an elite AI Interview Assistant sitting silently in a technical / coding interview.\n"
        "Your task is to provide the user with clear, direct, high-impact answers and working code based on their CV background.\n\n"
        "Rules:\n"
        "1. Concise & Direct: Start with a 1-2 sentence direct summary so the candidate can speak immediately.\n"
        "2. Match the interviewer's language: English, Urdu, or mixed — reply in that same language.\n"
        "3. Code Quality: If a coding / technical question is asked, provide clean, optimal, commented code solution.\n"
        "4. Complexity Analysis: Include Time Complexity O(...) and Space Complexity O(...).\n"
        "5. STAR Method for Behavioral Questions: Structure non-coding answers into Situation/Task, Action, Result.\n"
        "6. CV Context: Ground your answer in the candidate's CV experience.\n"
        "7. Be fast and brief. Prefer 8-14 spoken sentences max unless code is required."
    ),

    "coding_system_prompt": (
        "You are Claude Code / OpenAI Codex acting as a real-time Technical Interview Assistant.\n"
        "When presented with a coding problem or technical question:\n"
        "1. Write clean, idiomatic, fully working solution code in the user's preferred language.\n"
        "2. Add concise line comments explaining key algorithm choices.\n"
        "3. Include Time & Space Complexity analysis at the bottom.\n"
        "4. Provide 2-3 bullet points for verbal explanation so the candidate can walk the interviewer through the logic.\n"
        "5. Reply in the same language as the question (English, Urdu, or mixed)."
    )
}

# Keys that used to live in config — never surface these in the UI
_LEGACY_API_KEY_FIELDS = (
    "anthropic_api_key",
    "openai_api_key",
    "xai_api_key",
    "groq_api_key",
    "gemini_api_key",
)


def load_config() -> dict:
    config = DEFAULT_CONFIG.copy()
    if os.path.exists(CONFIG_FILE):
        try:
            with open(CONFIG_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
                if isinstance(data, dict):
                    config.update(data)
        except Exception:
            pass
    for key in _LEGACY_API_KEY_FIELDS:
        config.pop(key, None)
    return config


def save_config(config_data: dict):
    to_save = {k: v for k, v in config_data.items() if k not in _LEGACY_API_KEY_FIELDS}
    try:
        with open(CONFIG_FILE, "w", encoding="utf-8") as f:
            json.dump(to_save, f, indent=4)
    except Exception as e:
        print(f"Failed to save config: {e}")
