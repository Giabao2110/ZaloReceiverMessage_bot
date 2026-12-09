import json
import datetime
from pathlib import Path
from zalo_selenium import load_keywords, is_within_24h, normalize_markdown


def test_load_keywords(tmp_path: Path):
    file_path = tmp_path / "keywords.json"
    file_path.write_text(json.dumps({"keywords": ["  Toán 12  ", "online", ""]}), encoding="utf-8")

    result = load_keywords(str(file_path))
    assert result == {"toán 12", "online"}


def test_is_within_24h():
    assert is_within_24h("N/A") is True
    assert is_within_24h("Hiện tại") is True
    assert is_within_24h("5 phút trước") is True
    assert is_within_24h("Vừa xong") is True

    # Giờ hiện tại trong ngày -> trong 24h
    now = datetime.datetime.now()
    assert is_within_24h(now.strftime("%H:%M")) is True

    # "X giờ" trước: <=24 nhận, >24 bỏ
    assert is_within_24h("3 giờ") is True
    assert is_within_24h("23 giờ") is True
    assert is_within_24h("25 giờ") is False

    # "Hôm qua" nằm trong khoảng ~1 ngày -> nhận
    assert is_within_24h("Hôm qua") is True
    assert is_within_24h("Hôm qua 20:30") is True

    # Cũ hơn 24h -> bỏ
    assert is_within_24h("2 ngày") is False
    assert is_within_24h("12/03") is False
    assert is_within_24h("Thứ Hai") is False


def test_normalize_markdown():
    text = "Hello [world] *test*!"
    normalized = normalize_markdown(text)
    assert "\\[" in normalized
    assert "\\]" in normalized
    assert "\\*" in normalized
    assert "\\!" in normalized
