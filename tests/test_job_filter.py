import json
from pathlib import Path

from job_filter import (match_rules, load_rules, _group_matches,
                        classify_mode, load_mode_markers)


# --- Kiểm tra từng nhóm điều kiện ---

def test_group_any_substring():
    assert _group_matches({"any": ["online", "zoom"]}, "lớp dạy online") == ["online"]
    assert _group_matches({"any": ["online"]}, "dạy trực tiếp") is None


def test_group_any_word_boundary():
    # 'q1' theo ranh giới từ không dính vào 'q10'
    assert _group_matches({"any_word": ["q1"]}, "địa chỉ q1 gần chợ") == ["q1"]
    assert _group_matches({"any_word": ["q1"]}, "ở q10 quận 10") is None


def test_group_none_of():
    # none_of thỏa (trả danh sách rỗng) khi không chứa cụm cấm
    assert _group_matches({"none_of": ["online"]}, "dạy tại nhà") == []
    # none_of không thỏa khi chứa cụm cấm
    assert _group_matches({"none_of": ["online"]}, "dạy online") is None


# --- Luật nhỏ cho logic AND giữa nhóm, OR trong nhóm ---

SMALL_RULES = [
    {
        "name": "A",
        "all_of": [
            {"any": ["online", "trực tuyến"]},
            {"any": ["sinh viên", "tốt nghiệp"]},
        ],
    }
]


def test_rule_requires_all_groups():
    assert [r["name"] for r in match_rules("dạy online cho sinh viên", SMALL_RULES)] == ["A"]
    # thiếu nhóm đối tượng -> không khớp
    assert match_rules("dạy online cho học sinh lớp 5", SMALL_RULES) == []
    # thiếu nhóm online -> không khớp
    assert match_rules("gia sư là sinh viên dạy tại nhà", SMALL_RULES) == []


def test_rule_or_inside_group():
    assert match_rules("trực tuyến, nhận gia sư tốt nghiệp", SMALL_RULES)[0]["name"] == "A"


# --- Kiểm tra bộ luật thật trong keyword_config.json ---

CONFIG = str(Path(__file__).resolve().parent.parent / "keyword_config.json")


def rule_names(text):
    return {r["name"] for r in match_rules(text, load_rules(CONFIG))}


def test_config_loads_two_rules():
    rules = load_rules(CONFIG)
    assert len(rules) == 2


def test_online_rule_hits():
    names = rule_names("Cần gia sư dạy online môn Toán, ưu tiên sinh viên bách khoa")
    assert any("Online" in n for n in names)


def test_online_rule_graduate_hits():
    names = rule_names("Lớp dạy trực tuyến, yêu cầu gia sư đã tốt nghiệp đại học")
    assert any("Online" in n for n in names)


def test_online_rule_needs_audience():
    # có online nhưng không nhắc sinh viên/tốt nghiệp
    assert rule_names("Cần gia sư dạy online cho học sinh lớp 8") == set()


def test_offline_rule_hits():
    text = "Cần gia sư dạy kèm tại Bình Thạnh, ưu tiên sinh viên nam, dạy tại nhà"
    names = rule_names(text)
    assert any("Offline" in n for n in names)


def test_offline_rule_excludes_online():
    # Có đủ khu vực + sinh viên nam nhưng là lớp online -> luật offline bị loại
    text = "Dạy online cho sinh viên nam ở Bình Thạnh"
    assert all("Offline" not in n for n in rule_names(text))


def test_offline_rule_needs_male_marker():
    # Bình Thạnh + sinh viên nhưng KHÔNG ghi rõ nam -> không khớp luật offline
    text = "Cần gia sư là sinh viên dạy kèm tại Bình Thạnh"
    assert all("Offline" not in n for n in rule_names(text))


def test_nam_not_confused_with_nam_year():
    # 'năm' (năm học) có dấu, khác 'nam' (giới tính) -> không bị tính là yêu cầu nam
    text = "Gia sư sinh viên năm 2 dạy kèm tại Gò Vấp"
    assert all("Offline" not in n for n in rule_names(text))


def test_offline_rule_wrong_area():
    # Có sinh viên nam nhưng ở khu vực xa, ngoài danh sách -> không khớp
    text = "Cần sinh viên nam dạy kèm tại Quận 12"
    assert all("Offline" not in n for n in rule_names(text))


# --- Phân loại nhanh online / offline cho lệnh /online, /offline ---

MARKERS = load_mode_markers(CONFIG)


def test_classify_online():
    assert classify_mode("Cần gia sư dạy online môn Toán lớp 9", MARKERS) == "online"
    assert classify_mode("Lớp dạy trực tuyến qua Zoom cho học sinh", MARKERS) == "online"


def test_classify_offline():
    assert classify_mode("Cần gia sư dạy kèm tại nhà ở Bình Thạnh", MARKERS) == "offline"
    assert classify_mode("Lớp dạy tại trung tâm quận Phú Nhuận", MARKERS) == "offline"


def test_classify_online_wins_when_both():
    # Vừa online vừa có địa chỉ -> ưu tiên online
    assert classify_mode("Dạy online, nhà ở Gò Vấp, môn Lý", MARKERS) == "online"
    assert classify_mode("Lớp online cho học sinh, địa chỉ Bình Thạnh", MARKERS) == "online"


def test_classify_none_when_not_a_class():
    # Không có dấu hiệu lớp học -> bỏ qua
    assert classify_mode("mọi người ơi cho hỏi thăm chút", MARKERS) is None


def test_classify_none_when_no_mode_marker():
    # Là tin lớp nhưng không nói hình thức học -> không xếp loại được
    assert classify_mode("Cần gia sư môn Toán lương 200k/buổi", MARKERS) is None


def test_load_mode_markers_has_keys():
    assert set(MARKERS) >= {"online", "offline", "class"}
    assert "online" in MARKERS["online"]
