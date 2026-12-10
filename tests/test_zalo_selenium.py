import json
import datetime
from pathlib import Path
from zalo_selenium import (load_keywords, is_within_24h, normalize_markdown,
                           split_message_segments, heartbeat_due,
                           repair_corrupt_profile_files)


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


def test_split_message_segments_tach_nhieu_bai():
    bubble = (
        "BD572 Gv: Toán 10\n"
        "Dc: 138 Bùi Đình Tuý, Bình Thạnh\n"
        "\n"
        "BD395 Gv: Toán-Lý-Hoá 9\n"
        "Dc: 636 Điện Biên Phủ, Bình Thạnh\n"
        "12:50"
    )
    segs = split_message_segments(bubble)
    assert len(segs) == 2
    assert segs[0].startswith("BD572")
    # Dòng giờ cuối "12:50" bị loại khỏi đoạn thứ hai
    assert "12:50" not in segs[1]
    assert "Điện Biên Phủ" in segs[1]


def test_split_message_segments_bo_doan_qua_ngan():
    assert split_message_segments("ok\n\nTD098 Giáo viên: Toán 12 tại Phú Nhuận") == [
        "TD098 Giáo viên: Toán 12 tại Phú Nhuận"
    ]
    assert split_message_segments("") == []


def test_heartbeat_due():
    # 0 giờ -> tắt heartbeat
    assert heartbeat_due(0, 10 ** 9, 0) is False
    # chưa đủ thời gian
    assert heartbeat_due(1000.0, 1000.0 + 3600, 12) is False
    # đủ 12 giờ
    assert heartbeat_due(0.0, 12 * 3600, 12) is True
    assert heartbeat_due(0.0, 13 * 3600, 12) is True


def test_repair_corrupt_profile_files(tmp_path: Path):
    default = tmp_path / "Default"
    default.mkdir()

    empty_pref = default / "Preferences"
    empty_pref.write_text("", encoding="utf-8")           # 0 byte -> hỏng

    bad_json = default / "Secure Preferences"
    bad_json.write_text("{not valid", encoding="utf-8")   # JSON hỏng

    good_state = tmp_path / "Local State"
    good_state.write_text(json.dumps({"a": 1}), encoding="utf-8")  # hợp lệ -> giữ

    # File quan trọng chứa đăng nhập, không được đụng tới
    (default / "Cookies").write_bytes(b"\x00binary-sqlite")

    repair_corrupt_profile_files(tmp_path)

    assert not empty_pref.exists()      # file rỗng bị xóa
    assert not bad_json.exists()        # JSON hỏng bị xóa
    assert good_state.exists()          # JSON hợp lệ được giữ
    assert (default / "Cookies").exists()  # dữ liệu đăng nhập được giữ nguyên
