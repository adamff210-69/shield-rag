"""
API Key Pool & Rate-Limit Fallback Manager for Groq and LLM Services.

Provides:
- Multi-key ingestion from .env (comma-separated, backup vars, multiple keys)
- Automatic detection of HTTP 429 Rate Limits, TPM/RPM limits, and temporary outages
- Seamless in-flight key rotation and cooldown tracking
- Secondary fallback to high-throughput models (e.g., llama-3.1-8b-instant) if all keys hit 70B TPM limits
"""

import os
import re
import time
from typing import List, Dict, Any, Optional


def mask_key(key: Optional[str]) -> str:
    """Return a safe masked string for display (e.g., gsk_...8jip)."""
    if not key or len(key.strip()) < 8:
        return "None"
    k = key.strip()
    prefix = k[:7] if k.startswith("gsk_") else k[:4]
    suffix = k[-4:]
    return f"{prefix}...{suffix}"


def is_rate_limit_error(error: Exception) -> bool:
    """Determine if an exception is caused by a rate limit (HTTP 429) or quota exhaustion."""
    err_msg = str(error).lower()
    patterns = [
        "429",
        "rate_limit",
        "rate limit",
        "rate_limit_exceeded",
        "too many requests",
        "tokens per minute",
        "requests per minute",
        "tpm",
        "rpm",
        "quota exceeded",
        "resource has been exhausted",
        "resource_exhausted",
        "exceeded your current quota"
    ]
    return any(p in err_msg for p in patterns)


class GroqKeyPool:
    """Manages multiple Groq API keys with rotation and rate-limit tracking."""

    def __init__(self, cooldown_seconds: int = 60):
        self.cooldown_seconds = cooldown_seconds
        self._key_cooldowns: Dict[str, float] = {}

    def get_configured_keys(self, override_key: Optional[str] = None) -> List[str]:
        """
        Collect all configured keys in order of precedence:
        1. Explicit override (if provided from request or UI)
        2. Environment variables (.env):
           - GROQ_API_KEY (supports comma or semicolon separated list)
           - GROQ_API_KEYS (supports comma/newline/semicolon separated list)
           - GROQ_FALLBACK_KEYS, GROQ_BACKUP_KEYS
           - GROQ_API_KEY_1, GROQ_API_KEY_2, GROQ_API_KEY_3, etc.
           - GROQ_API_KEY_FALLBACK_1, GROQ_API_KEY_FALLBACK_2
        """
        raw_candidates = []

        if override_key and override_key.strip():
            raw_candidates.append(override_key.strip())

        env_vars = [
            "GROQ_API_KEY",
            "GROQ_API_KEYS",
            "GROQ_FALLBACK_KEYS",
            "GROQ_BACKUP_KEYS",
            "GROQ_API_KEY_1",
            "GROQ_API_KEY_2",
            "GROQ_API_KEY_3",
            "GROQ_API_KEY_4",
            "GROQ_API_KEY_5",
            "GROQ_API_KEY_FALLBACK_1",
            "GROQ_API_KEY_FALLBACK_2",
        ]

        for var_name in env_vars:
            val = os.getenv(var_name)
            if val and val.strip():
                raw_candidates.append(val.strip())

        parsed_keys: List[str] = []
        for item in raw_candidates:
            parts = re.split(r'[,;\n\r]+', item)
            for p in parts:
                cleaned = p.strip().strip('"').strip("'")
                if cleaned and cleaned not in parsed_keys:
                    parsed_keys.append(cleaned)

        return parsed_keys

    def is_key_cooling_down(self, key: str) -> bool:
        """Check if key was recently flagged as rate-limited."""
        expiry = self._key_cooldowns.get(key, 0.0)
        return time.time() < expiry

    def mark_key_rate_limited(self, key: str):
        """Mark key as rate-limited for cooldown duration."""
        self._key_cooldowns[key] = time.time() + self.cooldown_seconds

    def get_available_keys(self, override_key: Optional[str] = None) -> List[str]:
        """Get list of keys prioritized with non-cooling keys first."""
        all_keys = self.get_configured_keys(override_key)
        ready_keys = [k for k in all_keys if not self.is_key_cooling_down(k)]
        cooling_keys = [k for k in all_keys if self.is_key_cooling_down(k)]
        return ready_keys + cooling_keys


# Global singleton instance
GLOBAL_KEY_POOL = GroqKeyPool()

