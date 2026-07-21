"""Tests for the security suite — vault, validator, rate limiter, PII."""

import pytest
import tempfile
from pathlib import Path

from maui_photo.core.config import Config
from maui_photo.modules.security import (
    SecuritySuite, CredentialVault, UploadValidator, RateLimiter, PIIProtector,
)


class TestCredentialVault:
    def test_mock_mode(self):
        vault = CredentialVault(mock_mode=True)
        vault.store_credential("instagram_key", "secret123")
        assert vault.get_credential("instagram_key") == "secret123"

    def test_encrypt_decrypt_roundtrip(self):
        vault = CredentialVault(mock_mode=True)
        encrypted = vault.encrypt("my_secret")
        assert encrypted != "my_secret"  # Should be encoded
        decrypted = vault.decrypt(encrypted)
        assert decrypted == "my_secret"

    def test_store_and_retrieve(self):
        vault = CredentialVault(mock_mode=True)
        vault.store_credential("api_key", "abc123")
        vault.store_credential("api_secret", "def456")
        assert vault.get_credential("api_key") == "abc123"
        assert vault.get_credential("api_secret") == "def456"
        assert vault.get_credential("nonexistent") is None

    def test_list_credentials(self):
        vault = CredentialVault(mock_mode=True)
        vault.store_credential("key1", "val1")
        vault.store_credential("key2", "val2")
        names = vault.list_credentials()
        assert "key1" in names
        assert "key2" in names

    def test_delete_credential(self):
        vault = CredentialVault(mock_mode=True)
        vault.store_credential("to_delete", "value")
        assert vault.delete_credential("to_delete") is True
        assert vault.get_credential("to_delete") is None
        assert vault.delete_credential("nonexistent") is False

    def test_non_mock_encrypt(self):
        """Test with a real key (not mock mode)."""
        vault = CredentialVault(key="my-secret-key", mock_mode=False)
        encrypted = vault.encrypt("test_value")
        decrypted = vault.decrypt(encrypted)
        assert decrypted == "test_value"


class TestUploadValidator:
    def test_validate_image_not_found(self):
        result = UploadValidator.validate_image("/nonexistent/photo.jpg")
        assert result["valid"] is False
        assert "File not found" in result["errors"][0]

    def test_validate_image_bad_extension(self, tmp_path):
        fake = tmp_path / "photo.txt"
        fake.write_text("not an image")
        result = UploadValidator.validate_image(str(fake))
        assert result["valid"] is False
        assert any("Unsupported" in e for e in result["errors"])

    def test_validate_image_valid_jpeg(self, tmp_path):
        fake = tmp_path / "photo.jpg"
        # Write minimal JPEG header
        fake.write_bytes(b"\xff\xd8\xff\xe0" + b"\x00" * 100)
        result = UploadValidator.validate_image(str(fake))
        assert result["valid"] is True

    def test_validate_image_bad_jpeg_header(self, tmp_path):
        fake = tmp_path / "photo.jpg"
        fake.write_bytes(b"NOT_A_JPEG" + b"\x00" * 100)
        result = UploadValidator.validate_image(str(fake))
        assert result["valid"] is False
        assert any("valid JPEG" in e for e in result["errors"])

    def test_validate_video_not_found(self):
        result = UploadValidator.validate_video("/nonexistent/video.mp4")
        assert result["valid"] is False

    def test_validate_video_bad_extension(self, tmp_path):
        fake = tmp_path / "video.txt"
        fake.write_text("not a video")
        result = UploadValidator.validate_video(str(fake))
        assert result["valid"] is False


class TestRateLimiter:
    def test_mock_mode_allows_everything(self):
        limiter = RateLimiter(mock_mode=True)
        for _ in range(100):
            assert limiter.can_post("instagram") is True

    def test_real_mode_under_limit(self):
        limiter = RateLimiter(mock_mode=False)
        limiter.configure("test_platform", max_calls=5, window_seconds=60)
        for _ in range(5):
            assert limiter.can_post("test_platform") is True

    def test_real_mode_over_limit(self):
        limiter = RateLimiter(mock_mode=False)
        limiter.configure("test_platform", max_calls=3, window_seconds=60)
        for _ in range(3):
            limiter.can_post("test_platform")
        assert limiter.can_post("test_platform") is False

    def test_rate_limit_status(self):
        limiter = RateLimiter(mock_mode=False)
        limiter.configure("test_platform", max_calls=10, window_seconds=60)
        limiter.record("test_platform")
        limiter.record("test_platform")
        status = limiter.status("test_platform")
        assert status["calls_made"] == 2
        assert status["calls_remaining"] == 8


class TestPIIProtector:
    def test_redact_email(self):
        text = "Contact jane@example.com for details"
        redacted = PIIProtector.redact(text)
        assert "jane@example.com" not in redacted
        assert "[EMAIL REDACTED]" in redacted

    def test_redact_phone(self):
        text = "Call 555-123-4567 now"
        redacted = PIIProtector.redact(text)
        assert "555-123-4567" not in redacted
        assert "[PHONE REDACTED]" in redacted

    def test_redact_credit_card(self):
        text = "Card: 1234 5678 9012 3456"
        redacted = PIIProtector.redact(text)
        assert "1234 5678 9012 3456" not in redacted
        assert "[CARD REDACTED]" in redacted

    def test_redact_dict(self):
        data = {
            "customer_name": "Jane Doe",
            "customer_email": "jane@example.com",
            "order_id": "ord-001",
            "api_key": "secret123",
        }
        redacted = PIIProtector.redact_dict(data)
        assert redacted["customer_email"] == "[REDACTED]"
        assert redacted["api_key"] == "[REDACTED]"
        assert redacted["customer_name"] == "Jane Doe"  # Names not redacted by default
        assert redacted["order_id"] == "ord-001"

    def test_redact_dict_nested(self):
        data = {"outer": {"email": "test@test.com", "safe": "ok"}}
        redacted = PIIProtector.redact_dict(data)
        assert redacted["outer"]["email"] == "[REDACTED]"
        assert redacted["outer"]["safe"] == "ok"


class TestSecuritySuite:
    def test_full_suite(self):
        suite = SecuritySuite(Config(mock_mode=True))
        suite.store_credential("test", "value")
        assert suite.get_credential("test") == "value"

    def test_validate_upload(self, tmp_path):
        suite = SecuritySuite(Config(mock_mode=True))
        fake = tmp_path / "photo.jpg"
        fake.write_bytes(b"\xff\xd8\xff\xe0" + b"\x00" * 100)
        result = suite.validate_upload(str(fake))
        assert result["valid"] is True

    def test_rate_limit_check(self):
        suite = SecuritySuite(Config(mock_mode=True))
        assert suite.check_rate_limit("instagram") is True

    def test_redact_for_output(self):
        suite = SecuritySuite(Config(mock_mode=True))
        data = {"email": "test@test.com", "name": "Jane"}
        redacted = suite.redact_for_output(data)
        assert redacted["email"] == "[REDACTED]"