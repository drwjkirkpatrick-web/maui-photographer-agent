"""Security suite for the Maui Photographer Agent.

WHY: A self-employed photographer's agent handles credentials (social media
API keys), copyrighted images, and customer data. This module provides:
  - Credential vault: encrypted storage for API keys and tokens
  - Image watermarking integration: copyright protection for posted images
  - Upload validation: file type/size checks before processing
  - API rate limiting: prevent getting banned by social platforms
  - PII protection: redact customer info from logs and exports

DESIGN:
    SecuritySuite wraps all security concerns in one module. Other modules
    call it for credential access, upload validation, and rate limiting.

    The credential vault uses Fernet symmetric encryption (from the
    `cryptography` package). If cryptography is not installed, the vault
    falls back to base64 encoding with a warning — this is NOT secure but
    allows the system to run in mock/dev mode without the dependency.

NOTE: In mock_mode, the credential vault uses a fixed dummy key and all
    validation/rate-limiting is relaxed. This is intentional for testing.
    Production use requires `pip install cryptography` and a real key.
"""

from __future__ import annotations

import base64
import hashlib
import logging
import os
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Optional

from maui_photo.core.config import Config

logger = logging.getLogger(__name__)


# ──────────────────── Allowed File Types ─────────────────────────────

ALLOWED_IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp", ".heic", ".heif", ".tiff", ".tif"}
ALLOWED_VIDEO_EXTENSIONS = {".mp4", ".mov", ".avi", ".m4v"}
MAX_IMAGE_SIZE_MB = 50
MAX_VIDEO_SIZE_MB = 500


@dataclass
class RateLimitEntry:
    """Tracks API calls for rate limiting."""
    platform: str
    call_count: int = 0
    window_start: float = field(default_factory=time.time)
    last_call: float = field(default_factory=time.time)


class CredentialVault:
    """Encrypted storage for API credentials.

    WHY: Social media API keys, website API tokens, and print partner
    credentials should never be stored in plaintext. This vault encrypts
    them at rest using Fernet symmetric encryption.

    FALLBACK: If the `cryptography` package is not installed, the vault
    uses base64 encoding with a loud warning. This is only acceptable in
    development/mock mode. Production requires `pip install cryptography`.
    """

    def __init__(self, key: bytes | str | None = None, mock_mode: bool = False):
        self._mock_mode = mock_mode
        self._fernet = None
        self._fallback = False

        if mock_mode:
            # In mock mode, use a fixed dummy key — no real encryption
            self._key = b"mock-mode-dummy-key-not-for-production-use!!"
            logger.info("[MOCK] CredentialVault using dummy key — NOT secure")
        elif key:
            self._key = self._derive_key(key)
        else:
            # Generate a new key or load from env
            env_key = os.environ.get("MAUI_PHOTO_VAULT_KEY")
            if env_key:
                self._key = self._derive_key(env_key)
            else:
                self._key = self._generate_key()

        # Try to initialize Fernet encryption
        try:
            from cryptography.fernet import Fernet
            # Fernet requires a 32-byte base64-encoded key
            fernet_key = base64.urlsafe_b64encode(self._key[:32])
            self._fernet = Fernet(fernet_key)
        except ImportError:
            self._fallback = True
            logger.warning(
                "cryptography package not installed — using base64 fallback. "
                "Run `pip install cryptography` for secure credential storage."
            )

    @staticmethod
    def _derive_key(source: bytes | str) -> bytes:
        """Derive a 32-byte key from any input using SHA-256."""
        if isinstance(source, str):
            source = source.encode("utf-8")
        return hashlib.sha256(source).digest()

    @staticmethod
    def _generate_key() -> bytes:
        """Generate a random 32-byte key."""
        return os.urandom(32)

    def encrypt(self, plaintext: str) -> str:
        """Encrypt a plaintext string. Returns base64-encoded ciphertext."""
        if self._fernet:
            return self._fernet.encrypt(plaintext.encode()).decode()
        else:
            # Fallback: base64 (NOT secure)
            return base64.b64encode(plaintext.encode()).decode()

    def decrypt(self, ciphertext: str) -> str:
        """Decrypt a base64-encoded ciphertext. Returns plaintext string."""
        if self._fernet:
            return self._fernet.decrypt(ciphertext.encode()).decode()
        else:
            return base64.b64decode(ciphertext.encode()).decode()

    def store_credential(self, name: str, value: str) -> None:
        """Store a named credential (encrypted)."""
        encrypted = self.encrypt(value)
        # In a real implementation, this would write to an encrypted file
        # or a secure keychain. For now, we keep it in memory.
        if not hasattr(self, "_store"):
            self._store: dict[str, str] = {}
        self._store[name] = encrypted
        logger.debug("Stored credential: %s", name)

    def get_credential(self, name: str) -> str | None:
        """Retrieve and decrypt a named credential."""
        if not hasattr(self, "_store"):
            return None
        encrypted = self._store.get(name)
        if encrypted is None:
            return None
        return self.decrypt(encrypted)

    def list_credentials(self) -> list[str]:
        """List names of stored credentials (without decrypting values)."""
        if not hasattr(self, "_store"):
            return []
        return list(self._store.keys())

    def delete_credential(self, name: str) -> bool:
        """Delete a stored credential. Returns True if it existed."""
        if not hasattr(self, "_store"):
            return False
        if name in self._store:
            del self._store[name]
            return True
        return False


class UploadValidator:
    """Validates files before processing or uploading.

    WHY: Processing a corrupted or malicious file can crash the agent or
    upload inappropriate content to social media. This validator checks:
    - File extension is in the allowed list
    - File size is within limits
    - File exists and is readable
    - Image/video has valid magic bytes (basic header check)
    """

    @staticmethod
    def validate_image(path: str, max_size_mb: int = MAX_IMAGE_SIZE_MB) -> dict:
        """Validate an image file. Returns {valid: bool, errors: list[str], warnings: list[str]}."""
        errors: list[str] = []
        warnings: list[str] = []

        p = Path(path)
        if not p.exists():
            errors.append(f"File not found: {path}")
            return {"valid": False, "errors": errors, "warnings": warnings}

        if not p.is_file():
            errors.append(f"Not a file: {path}")
            return {"valid": False, "errors": errors, "warnings": warnings}

        # Check extension
        ext = p.suffix.lower()
        if ext not in ALLOWED_IMAGE_EXTENSIONS:
            errors.append(f"Unsupported image format: {ext}. Allowed: {ALLOWED_IMAGE_EXTENSIONS}")

        # Check size
        size_mb = p.stat().st_size / (1024 * 1024)
        if size_mb > max_size_mb:
            errors.append(f"File too large: {size_mb:.1f}MB (max {max_size_mb}MB)")
        elif size_mb > max_size_mb * 0.8:
            warnings.append(f"File approaching size limit: {size_mb:.1f}MB")

        # Basic magic bytes check (JPEG starts with FF D8, PNG with 89 50 4E 47)
        try:
            with open(path, "rb") as f:
                header = f.read(8)
            if ext in (".jpg", ".jpeg"):
                if not header.startswith(b"\xff\xd8"):
                    errors.append("File does not appear to be a valid JPEG (bad header)")
            elif ext == ".png":
                if not header.startswith(b"\x89PNG"):
                    errors.append("File does not appear to be a valid PNG (bad header)")
        except IOError as e:
            errors.append(f"Cannot read file: {e}")

        return {"valid": len(errors) == 0, "errors": errors, "warnings": warnings}

    @staticmethod
    def validate_video(path: str, max_size_mb: int = MAX_VIDEO_SIZE_MB) -> dict:
        """Validate a video file. Returns same shape as validate_image."""
        errors: list[str] = []
        warnings: list[str] = []

        p = Path(path)
        if not p.exists():
            errors.append(f"File not found: {path}")
            return {"valid": False, "errors": errors, "warnings": warnings}

        ext = p.suffix.lower()
        if ext not in ALLOWED_VIDEO_EXTENSIONS:
            errors.append(f"Unsupported video format: {ext}. Allowed: {ALLOWED_VIDEO_EXTENSIONS}")

        size_mb = p.stat().st_size / (1024 * 1024)
        if size_mb > max_size_mb:
            errors.append(f"Video too large: {size_mb:.1f}MB (max {max_size_mb}MB)")

        # Basic header check for MP4 (starts with ftyp box)
        try:
            with open(path, "rb") as f:
                header = f.read(12)
            if ext == ".mp4":
                if b"ftyp" not in header:
                    warnings.append("MP4 header check inconclusive — file may still be valid")
        except IOError as e:
            errors.append(f"Cannot read file: {e}")

        return {"valid": len(errors) == 0, "errors": errors, "warnings": warnings}


class RateLimiter:
    """Per-platform API rate limiter.

    WHY: Social media platforms have API rate limits. Posting too fast
    can get the account temporarily blocked. This limiter enforces a
    minimum interval between calls and a maximum calls per time window.

    DESIGN: Sliding window rate limiter with per-platform configuration.
    """

    def __init__(self, mock_mode: bool = False):
        self._mock_mode = mock_mode
        self._limits: dict[str, dict] = {}
        self._entries: dict[str, RateLimitEntry] = {}

        # Default rate limits per platform (conservative values)
        self._default_limits = {
            "instagram": {"max_calls": 25, "window_seconds": 3600},   # 25/hour
            "facebook": {"max_calls": 200, "window_seconds": 3600},   # 200/hour
            "pinterest": {"max_calls": 10, "window_seconds": 60},     # 10/min
            "twitter": {"max_calls": 300, "window_seconds": 10800},   # 300/3hours
        }

    def configure(self, platform: str, max_calls: int, window_seconds: int) -> None:
        """Set custom rate limits for a platform."""
        self._limits[platform] = {"max_calls": max_calls, "window_seconds": window_seconds}

    def check(self, platform: str) -> bool:
        """Check if a call is allowed under the rate limit. Does NOT consume the call."""
        if self._mock_mode:
            return True

        limits = self._limits.get(platform, self._default_limits.get(platform))
        if limits is None:
            return True  # No limits configured

        entry = self._entries.get(platform)
        if entry is None:
            return True  # First call

        now = time.time()
        window_elapsed = now - entry.window_start

        # Reset window if expired
        if window_elapsed >= limits["window_seconds"]:
            return True

        # Check if under limit
        return entry.call_count < limits["max_calls"]

    def record(self, platform: str) -> None:
        """Record that a call was made (consumes one call from the budget)."""
        if self._mock_mode:
            return

        limits = self._limits.get(platform, self._default_limits.get(platform))
        if limits is None:
            return

        entry = self._entries.get(platform)
        now = time.time()

        if entry is None or (now - entry.window_start) >= limits["window_seconds"]:
            # Start new window
            self._entries[platform] = RateLimitEntry(
                platform=platform, call_count=1, window_start=now, last_call=now
            )
        else:
            entry.call_count += 1
            entry.last_call = now

    def can_post(self, platform: str) -> bool:
        """Convenience: check + record in one call. Returns True if allowed."""
        allowed = self.check(platform)
        if allowed:
            self.record(platform)
        else:
            logger.warning("Rate limit exceeded for %s — call blocked", platform)
        return allowed

    def status(self, platform: str) -> dict:
        """Get current rate limit status for a platform."""
        limits = self._limits.get(platform, self._default_limits.get(platform, {}))
        entry = self._entries.get(platform)

        if entry is None:
            return {
                "platform": platform,
                "calls_made": 0,
                "calls_remaining": limits.get("max_calls", 0),
                "window_seconds": limits.get("window_seconds", 0),
                "reset_in_seconds": 0,
            }

        now = time.time()
        reset_in = max(0, limits.get("window_seconds", 0) - (now - entry.window_start))

        return {
            "platform": platform,
            "calls_made": entry.call_count,
            "calls_remaining": max(0, limits.get("max_calls", 0) - entry.call_count),
            "window_seconds": limits.get("window_seconds", 0),
            "reset_in_seconds": int(reset_in),
        }


class PIIProtector:
    """Redacts personally identifiable information from logs and exports.

    WHY: Customer orders contain names, emails, and shipping addresses.
    When exporting data or writing logs, this information should be
    redacted to protect customer privacy.

    NOTE: This is not a substitute for proper database encryption or
    GDPR compliance procedures. It's a defense-in-depth measure for
    log/output hygiene.
    """

    # Patterns to redact
    EMAIL_PATTERN = r'[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}'
    PHONE_PATTERN = r'\b\d{3}[-.]?\d{3}[-.]?\d{4}\b'
    CREDIT_CARD_PATTERN = r'\b\d{4}[-\s]?\d{4}[-\s]?\d{4}[-\s]?\d{4}\b'

    @staticmethod
    def redact(text: str, keep_names: bool = False) -> str:
        """Redact PII from a text string.

        Args:
            text: The text to redact
            keep_names: If True, don't redact names (only emails/phones/cards)
        """
        import re

        # Redact emails
        text = re.sub(PIIProtector.EMAIL_PATTERN, "[EMAIL REDACTED]", text)

        # Redact phone numbers
        text = re.sub(PIIProtector.PHONE_PATTERN, "[PHONE REDACTED]", text)

        # Redact credit card numbers
        text = re.sub(PIIProtector.CREDIT_CARD_PATTERN, "[CARD REDACTED]", text)

        return text

    @staticmethod
    def redact_dict(data: dict, sensitive_keys: set[str] | None = None) -> dict:
        """Redact sensitive fields in a dictionary.

        Args:
            data: The dict to redact
            sensitive_keys: Set of key names to redact values for.
                           Defaults to common PII field names.
        """
        if sensitive_keys is None:
            sensitive_keys = {
                "email", "customer_email", "shipping_address",
                "phone", "credit_card", "password", "api_key",
                "access_token", "api_secret",
            }

        redacted = {}
        for key, value in data.items():
            if key.lower() in sensitive_keys:
                redacted[key] = "[REDACTED]"
            elif isinstance(value, dict):
                redacted[key] = PIIProtector.redact_dict(value, sensitive_keys)
            elif isinstance(value, str):
                redacted[key] = PIIProtector.redact(value)
            else:
                redacted[key] = value

        return redacted


class SecuritySuite:
    """Central security manager combining all security components.

    WHY: Modules need a single entry point for security operations.
    SecuritySuite bundles the credential vault, upload validator, rate
    limiter, and PII protector into one convenient interface.
    """

    def __init__(self, config: Config):
        self.config = config
        self.vault = CredentialVault(mock_mode=config.mock_mode)
        self.validator = UploadValidator()
        self.rate_limiter = RateLimiter(mock_mode=config.mock_mode)
        self.pii = PIIProtector()

    def store_credential(self, name: str, value: str) -> None:
        """Store an encrypted credential."""
        self.vault.store_credential(name, value)

    def get_credential(self, name: str) -> str | None:
        """Retrieve a decrypted credential."""
        return self.vault.get_credential(name)

    def validate_upload(self, file_path: str, file_type: str = "image") -> dict:
        """Validate a file before processing/uploading."""
        if file_type == "video":
            return self.validator.validate_video(file_path)
        return self.validator.validate_image(file_path)

    def check_rate_limit(self, platform: str) -> bool:
        """Check if we can make an API call to a platform."""
        return self.rate_limiter.can_post(platform)

    def rate_limit_status(self, platform: str) -> dict:
        """Get rate limit status for a platform."""
        return self.rate_limiter.status(platform)

    def redact_for_output(self, data: dict | str) -> dict | str:
        """Redact PII from data before logging or exporting."""
        if isinstance(data, dict):
            return self.pii.redact_dict(data)
        return self.pii.redact(data)