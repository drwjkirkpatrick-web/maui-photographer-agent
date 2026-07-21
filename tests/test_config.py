"""Tests for configuration loading, validation, and serialization."""

import os
import pytest
import yaml
from pathlib import Path
from tempfile import TemporaryDirectory

from maui_photo.core.config import (
    Config, ConfigError, SocialPlatformConfig, PrintPartner,
    PostingSchedule, ENV_VAR, MOCK_ENV_VAR,
)


class TestConfigDefaults:
    def test_default_config(self):
        cfg = Config()
        assert cfg.mock_mode is True
        assert cfg.photographer_name == "Maui Photographer"
        assert cfg.dashboard_port == 9194
        assert cfg.attribution_window_days == 30

    def test_default_pricing(self):
        cfg = Config()
        assert cfg.get_price_for_size("8x10") == 45.0
        assert cfg.get_price_for_size("unknown") == 0.0


class TestConfigFromYaml:
    def test_load_valid_yaml(self, tmp_path):
        config_data = {
            "photographer_name": "Test Photographer",
            "business_name": "Test Studio",
            "mock_mode": False,
            "dashboard_port": 8080,
            "social_platforms": {
                "instagram": {"enabled": True, "api_key": "test123"},
                "facebook": {"enabled": False},
            },
            "pricing_defaults": {"8x10": 50.0, "16x20": 150.0},
            "posting_schedule": {"posts_per_day": 6, "optimal_hours": [6, 9, 12, 18]},
            "print_partners": [{"name": "Test Lab", "api_endpoint": "https://example.com"}],
        }
        config_file = tmp_path / "config.yaml"
        with open(config_file, "w") as f:
            yaml.safe_dump(config_data, f)

        cfg = Config.from_yaml(config_file)
        assert cfg.photographer_name == "Test Photographer"
        assert cfg.mock_mode is False
        assert cfg.dashboard_port == 8080
        assert cfg.is_platform_enabled("instagram") is True
        assert cfg.is_platform_enabled("facebook") is False
        assert cfg.is_platform_enabled("twitter") is False
        assert cfg.get_price_for_size("8x10") == 50.0
        assert cfg.posting_schedule.posts_per_day == 6
        assert len(cfg.print_partners) == 1
        assert cfg.print_partners[0].name == "Test Lab"

    def test_load_missing_file_returns_defaults(self):
        cfg = Config.from_yaml("/nonexistent/path/config.yaml")
        assert cfg.mock_mode is True
        assert cfg.photographer_name == "Maui Photographer"

    def test_load_invalid_yaml_raises(self, tmp_path):
        bad_file = tmp_path / "bad.yaml"
        bad_file.write_text("invalid: yaml: content: [")
        with pytest.raises(ConfigError):
            Config.from_yaml(bad_file)

    def test_env_var_override(self, tmp_path):
        config_file = tmp_path / "config.yaml"
        config_file.write_text("photographer_name: Env Test")
        os.environ[ENV_VAR] = str(config_file)
        try:
            cfg = Config.from_yaml()
            assert cfg.photographer_name == "Env Test"
        finally:
            del os.environ[ENV_VAR]


class TestMockModeOverride:
    def test_env_mock_true(self, tmp_path):
        config_file = tmp_path / "config.yaml"
        config_file.write_text("mock_mode: false")
        os.environ[MOCK_ENV_VAR] = "true"
        try:
            cfg = Config.from_yaml(config_file)
            assert cfg.mock_mode is True
        finally:
            del os.environ[MOCK_ENV_VAR]

    def test_env_mock_false(self, tmp_path):
        config_file = tmp_path / "config.yaml"
        config_file.write_text("mock_mode: true")
        os.environ[MOCK_ENV_VAR] = "false"
        try:
            cfg = Config.from_yaml(config_file)
            assert cfg.mock_mode is False
        finally:
            del os.environ[MOCK_ENV_VAR]


class TestConfigSave:
    def test_save_and_reload(self, tmp_path):
        cfg = Config(
            photographer_name="Save Test",
            business_name="Save Studio",
            mock_mode=False,
            dashboard_port=9999,
        )
        config_file = tmp_path / "saved.yaml"
        cfg.save(config_file)

        cfg2 = Config.from_yaml(config_file)
        assert cfg2.photographer_name == "Save Test"
        assert cfg2.mock_mode is False
        assert cfg2.dashboard_port == 9999


class TestConfigHelpers:
    def test_is_platform_enabled_not_configured(self):
        cfg = Config()
        assert cfg.is_platform_enabled("instagram") is False

    def test_get_platform_config(self):
        cfg = Config(social_platforms={
            "instagram": SocialPlatformConfig(enabled=True, api_key="key123"),
        })
        pc = cfg.get_platform_config("instagram")
        assert pc is not None
        assert pc.api_key == "key123"

        assert cfg.get_platform_config("twitter") is None

    def test_resolve_db_path_relative(self):
        cfg = Config()
        resolved = cfg.resolve_db_path("data/inventory.db")
        assert resolved.is_absolute()
        assert "data" in str(resolved)

    def test_resolve_db_path_absolute(self):
        cfg = Config()
        resolved = cfg.resolve_db_path("/tmp/test.db")
        assert resolved == Path("/tmp/test.db")