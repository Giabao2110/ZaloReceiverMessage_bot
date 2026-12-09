import json
import datetime
from pathlib import Path
from zalo_selenium import load_keywords, is_within_one_hour, normalize_markdown


def test_load_keywords(tmp_path: Path):
    file_path = tmp_path / "keywords.json"
    file_path.write_text(json.dumps({"keywords": ["  Toán 12  ", "online", ""]}), encoding="utf-8")

    result = load_keywords(str(file_path))
    assert result == {"toán 12", "online"}


def test_is_within_one_hour():
    assert is_within_one_hour("N/A") is True
    assert is_within_one_hour("Hiện tại") is True
    assert is_within_one_hour("5 phút trước") is True
    assert is_within_one_hour("Vừa xong") is True

    # Current hour:minute should be True
    now = datetime.datetime.now()
    now_str = now.strftime("%H:%M")
    assert is_within_one_hour(now_str) is True

    # "Hôm qua" or older dates should be False
    assert is_within_one_hour("Hôm qua") is False
    assert is_within_one_hour("12/03") is False


def test_normalize_markdown():
    text = "Hello [world] *test*!"
    normalized = normalize_markdown(text)
    assert "\\[" in normalized
    assert "\\]" in normalized
    assert "\\*" in normalized
    assert "\\!" in normalized
