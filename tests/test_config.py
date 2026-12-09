import os

import pytest

from config import load_config


def test_load_config_success(monkeypatch):
    monkeypatch.setenv("TELEGRAM_TOKEN", "abc")
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "123")
    monkeypatch.setenv("ZALO_OA_ACCESS_TOKEN", "zalo_token")
    monkeypatch.setenv("POLL_INTERVAL_SECONDS", "5")
    monkeypatch.setenv("MIN_SCAN_DELAY", "2")
    monkeypatch.setenv("MAX_SCAN_DELAY", "6")
    monkeypatch.setenv("SELENIUM_HEADLESS", "true")
    monkeypatch.setenv("KEYWORD_FILE", "foo.json")

    cfg = load_config()

    assert cfg.telegram_token == "abc"
    assert cfg.telegram_chat_id == "123"
    assert cfg.zalo_oa_access_token == "zalo_token"
    assert cfg.poll_interval_seconds == 5
    assert cfg.selenium_headless is True
    assert cfg.keyword_file == "foo.json"


def test_load_config_missing_value(monkeypatch):
    monkeypatch.delenv("TELEGRAM_TOKEN", raising=False)
    monkeypatch.delenv("TELEGRAM_CHAT_ID", raising=False)
    with pytest.raises(RuntimeError):
        load_config()


def test_ram_option_defaults(monkeypatch):
    monkeypatch.setenv("TELEGRAM_TOKEN", "abc")
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "123")
    for var in ("DISABLE_IMAGES", "RESTART_EVERY_MINUTES", "VISITED_MAX"):
        monkeypatch.delenv(var, raising=False)

    cfg = load_config()

    assert cfg.disable_images is True
    assert cfg.restart_every_minutes == 180
    assert cfg.visited_max == 5000


def test_ram_option_overrides(monkeypatch):
    monkeypatch.setenv("TELEGRAM_TOKEN", "abc")
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "123")
    monkeypatch.setenv("DISABLE_IMAGES", "false")
    monkeypatch.setenv("RESTART_EVERY_MINUTES", "0")
    monkeypatch.setenv("VISITED_MAX", "2000")

    cfg = load_config()

    assert cfg.disable_images is False
    assert cfg.restart_every_minutes == 0
    assert cfg.visited_max == 2000


def test_visited_max_floor(monkeypatch):
    monkeypatch.setenv("TELEGRAM_TOKEN", "abc")
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "123")
    monkeypatch.setenv("VISITED_MAX", "10")

    cfg = load_config()

    assert cfg.visited_max == 100


def test_deep_scan_defaults(monkeypatch):
    monkeypatch.setenv("TELEGRAM_TOKEN", "abc")
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "123")
    for var in ("DEEP_SCAN", "DEEP_SCAN_MAX_CHATS", "BUBBLES_PER_CHAT"):
        monkeypatch.delenv(var, raising=False)

    cfg = load_config()

    assert cfg.deep_scan is True
    assert cfg.deep_scan_max_chats == 15
    assert cfg.bubbles_per_chat == 10


def test_deep_scan_overrides(monkeypatch):
    monkeypatch.setenv("TELEGRAM_TOKEN", "abc")
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "123")
    monkeypatch.setenv("DEEP_SCAN", "false")
    monkeypatch.setenv("DEEP_SCAN_MAX_CHATS", "25")
    monkeypatch.setenv("BUBBLES_PER_CHAT", "4")

    cfg = load_config()

    assert cfg.deep_scan is False
    assert cfg.deep_scan_max_chats == 25
    assert cfg.bubbles_per_chat == 4


def test_resilience_defaults(monkeypatch):
    monkeypatch.setenv("TELEGRAM_TOKEN", "abc")
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "123")
    for var in ("KEEP_AWAKE", "STARTUP_ALERT", "HEARTBEAT_HOURS"):
        monkeypatch.delenv(var, raising=False)

    cfg = load_config()

    assert cfg.keep_awake is True
    assert cfg.startup_alert is True
    assert cfg.heartbeat_hours == 12.0


def test_resilience_overrides(monkeypatch):
    monkeypatch.setenv("TELEGRAM_TOKEN", "abc")
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "123")
    monkeypatch.setenv("KEEP_AWAKE", "false")
    monkeypatch.setenv("STARTUP_ALERT", "no")
    monkeypatch.setenv("HEARTBEAT_HOURS", "6")

    cfg = load_config()

    assert cfg.keep_awake is False
    assert cfg.startup_alert is False
    assert cfg.heartbeat_hours == 6.0
