"""User preferences: validated, persisted on the user record.

Only functional preferences live here. Unknown keys are dropped,
values are clamped to known choices, free text is length-capped.
"""
from typing import Any, Dict

DEFAULT_PREFERENCES: Dict[str, Any] = {
    "display_name": "",
    "language": "en",            # en | rw
    "timezone": "Africa/Kigali",
    "default_mode": "ask",       # ask | build
    "build_mode": "auto",        # auto | plan
    "theme": "dark",             # dark | light | system
    "accent": "cyan",            # cyan | violet | emerald | amber
    "custom_instructions": "",
    "response_style": "balanced",  # concise | balanced | detailed
    "preferred_framework": "",
    "voice_language": "auto",    # auto | en | rw
    "notifications": {"build": True, "billing": True, "usage": True,
                      "security": True},
    "data_improvement_consent": False,
    "project_memory": True,
}

_CHOICES = {
    "language": {"en", "rw"},
    "default_mode": {"ask", "build"},
    "build_mode": {"auto", "plan"},
    "theme": {"dark", "light", "system"},
    "accent": {"cyan", "violet", "emerald", "amber"},
    "response_style": {"concise", "balanced", "detailed"},
    "voice_language": {"auto", "en", "rw"},
}
_TEXT_CAPS = {"display_name": 80, "timezone": 60,
              "custom_instructions": 2000, "preferred_framework": 80}
_BOOL_KEYS = {"data_improvement_consent", "project_memory"}


def sanitize_preferences(raw: Any) -> Dict[str, Any]:
    """Merge ``raw`` over defaults, dropping anything invalid."""
    prefs = dict(DEFAULT_PREFERENCES)
    prefs["notifications"] = dict(DEFAULT_PREFERENCES["notifications"])
    if not isinstance(raw, dict):
        return prefs
    for key, choices in _CHOICES.items():
        value = raw.get(key)
        if isinstance(value, str) and value in choices:
            prefs[key] = value
    for key, cap in _TEXT_CAPS.items():
        value = raw.get(key)
        if isinstance(value, str):
            prefs[key] = value.strip()[:cap]
    for key in _BOOL_KEYS:
        if isinstance(raw.get(key), bool):
            prefs[key] = raw[key]
    notes = raw.get("notifications")
    if isinstance(notes, dict):
        for key in prefs["notifications"]:
            if isinstance(notes.get(key), bool):
                prefs["notifications"][key] = notes[key]
    return prefs
