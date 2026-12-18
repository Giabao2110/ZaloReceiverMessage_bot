import json
from pathlib import Path

from job_filter import (match_rules, load_rules, _group_matches,
                        classify_mode, load_mode_markers,
                        content_tokens, is_duplicate_job,
                        load_excluded_groups, is_excluded_group,
                        parse_salaries, high_salary_label, combined_match,
                        load_salary_thresholds, POTENTIAL_RULE_NAME,
                        is_female_only, load_male_only)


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


# --- Chống trùng theo nội dung job ---

# Cùng một job (mã TD191) đăng lại ở nhóm khác, sửa nhẹ (hoa thường, thêm "sắp xếp")
TD191_A = ("TD191 Sv Nam: Báo bài 3 \nTg: 5b/tuần, 1,5h/b, rảnh tối t2-t6 \n"
           "Hp: 3tr/tháng\nDc: 498/13 nguyễn văn khối, thông tây hội, gò vấp")
TD191_B = ("TD191 Sv Nam: Báo bài 3\nTg: 5b/tuần, 1,5h/b, rảnh tối T2-T6 sắp xếp\n"
           "Hp: 3tr/tháng\nDc: 498/13 Nguyễn Văn Khối, Thông Tây Hội, Gò Vấp")

# Hai lớp KHÁC nhau cùng trung tâm (cùng khuôn mẫu) -> không được coi là trùng
MDC_BB = ("Mã lớp: MĐC/BB4975\nDạy: BÁO BÀI LỚP 4\nSố học viên: 1hs\n"
          "Số buổi/ tuần: 4b\nTgian: 17h-19h\nHọc phí: 1.800.000đ/tháng\n"
          "Địa chỉ: hẻm 35 Trần Đình Xu, Cầu Kho, Quận 1\nYêu cầu: Sinh viên NAM/NỮ")
MDC_AV = ("Mã lớp: MĐC/AV4932\nDạy: ANH VĂN LỚP 9\nSố học viên: 1hs\n"
          "Số buổi/ tuần: 2b (thứ 5, CN)\nTgian: thứ 5 sau 18h\nHọc phí: 1.400.000đ/tháng\n"
          "Địa chỉ: hẻm 40 Lam Sơn, Phường 6, Bình Thạnh\nYêu cầu: Sinh viên NAM/NỮ")


def test_content_tokens_normalizes():
    toks = content_tokens("Mã  lớp: MĐC/AV4926 \n\n")
    assert "mã" in toks and "lớp" in toks and "mđc/av4926" in toks
    # token duy nhất, không trùng
    assert len(toks) == len(set(toks))


def test_duplicate_same_job_reposted():
    seen = [set(content_tokens(TD191_A))]
    # bản đăng lại (sửa nhẹ) phải bị coi là trùng
    assert is_duplicate_job(TD191_B, seen) is True
    # y hệt cũng trùng
    assert is_duplicate_job(TD191_A, seen) is True


def test_different_jobs_not_duplicate():
    seen = [set(content_tokens(MDC_BB))]
    # lớp khác dù cùng khuôn mẫu trung tâm -> KHÔNG trùng
    assert is_duplicate_job(MDC_AV, seen) is False
    # TD191 khác hẳn -> không trùng
    assert is_duplicate_job(TD191_A, seen) is False


def test_duplicate_empty_seen():
    assert is_duplicate_job(TD191_A, []) is False
    assert is_duplicate_job("", [set(content_tokens(TD191_A))]) is False


# --- Nhóm bỏ qua khi quét ---

def test_excluded_group_matches_case_insensitive_and_substring():
    ex = ["trade forex 3 miền"]
    assert is_excluded_group("TRADE FOREX 3 MIỀN", ex) is True
    # khớp dạng chứa (có thêm emoji/ký tự)
    assert is_excluded_group("🔥 TRADE FOREX 3 MIỀN 🔥", ex) is True
    # nhóm gia sư bình thường không bị loại
    assert is_excluded_group("GIA SƯ TÀI ĐỨC 7", ex) is False


def test_excluded_group_empty_list():
    assert is_excluded_group("TRADE FOREX 3 MIỀN", []) is False
    assert is_excluded_group("", ["trade forex 3 miền"]) is False


def test_load_excluded_groups_from_config():
    ex = load_excluded_groups(CONFIG)
    assert any("trade forex" in e for e in ex)
    # đã chuẩn hóa về chữ thường
    assert all(e == e.lower() for e in ex)


# --- Job tiềm năng: trích lương + ngưỡng cao ---

def _amounts(text):
    return {(v, u) for v, u in parse_salaries(text)}


def test_parse_salary_formats():
    assert (3_000_000, "month") in _amounts("Hp: 3tr/tháng")
    assert (2_000_000, "month") in _amounts("Học phí: 2.000.000đ/tháng")
    assert (250_000, "session") in _amounts("Lương 250k/buổi")
    assert (2_500_000, "month") in _amounts("lương 2tr5/tháng")
    assert (1_600_000, "month") in _amounts("1.600.000đ/tháng")


def test_parse_salary_ignores_non_money():
    # số buổi, lớp, số nhà... không bị tính là lương
    amts = _amounts("Dạy lớp 12, 5b/tuần, 1hs, hẻm 133 đường số 8")
    assert amts == set()


MK = load_mode_markers(CONFIG)


def test_high_salary_label_above_threshold():
    # tin tuyển lớp, 3tr/tháng >= 2.5tr -> job tiềm năng
    assert high_salary_label("Cần gia sư dạy kèm, học phí 3tr/tháng", MK) is not None
    # 250k/buổi >= 250k
    assert high_salary_label("Gia sư dạy kèm 250k/buổi", MK) is not None


def test_high_salary_label_below_threshold():
    assert high_salary_label("Gia sư dạy kèm, học phí 2.000.000đ/tháng", MK) is None


def test_high_salary_excludes_room_rent():
    # tin cho thuê phòng 5tr/tháng -> KHÔNG phải job
    assert high_salary_label("Cho thuê phòng trọ 5tr/tháng, cọc 1 tháng", MK) is None


def test_combined_match_adds_potential_rule():
    rules = load_rules(CONFIG)
    # Lớp online xa (Quận 12 ngoài vùng), lương cao -> chỉ khớp luật tiềm năng
    text = "Cần gia sư dạy online cho học sinh lớp 8, học phí 3tr/tháng, ở Quận 12"
    names = {m["name"] for m in combined_match(text, rules, MK, 2_500_000, 250_000)}
    assert POTENTIAL_RULE_NAME in names


def test_combined_match_no_potential_when_disabled():
    rules = load_rules(CONFIG)
    text = "Gia sư dạy kèm học phí 3tr/tháng"
    names = {m["name"] for m in combined_match(text, rules, MK, 0, 0)}
    assert POTENTIAL_RULE_NAME not in names


def test_load_salary_thresholds_from_config():
    month_min, session_min = load_salary_thresholds(CONFIG)
    assert month_min == 2_500_000
    assert session_min == 250_000


# --- Chỉ nhận job cho nam ---

def test_female_only_detection():
    # chỉ tuyển nữ -> True
    assert is_female_only("Cần gia sư nữ dạy kèm lớp 6") is True
    assert is_female_only("Ưu tiên nữ, sinh viên nữ") is True


def test_female_only_false_when_male_accepted():
    # có 'nam' hoặc 'nam/nữ' -> không phải chỉ-nữ
    assert is_female_only("Sinh viên NAM/NỮ đều được") is False
    assert is_female_only("gia sư nữ hoặc nam đều ok") is False
    # không nhắc giới tính -> không phải chỉ-nữ
    assert is_female_only("Cần gia sư dạy Toán lớp 9") is False


def test_nam_not_confused_with_nam_year_in_female_check():
    # 'năm 2' (năm học) không phải 'nam' giới tính -> vẫn là chỉ-nữ
    assert is_female_only("Cần gia sư nữ, sinh viên năm 2") is True


def test_combined_match_male_only_drops_female_job():
    rules = load_rules(CONFIG)
    text = "Cần gia sư nữ dạy online cho sinh viên, học phí 3tr/tháng"
    # male_only=False: vẫn khớp (online + lương cao)
    assert combined_match(text, rules, MK, 2_500_000, 250_000, male_only=False)
    # male_only=True: bị bỏ hoàn toàn
    assert combined_match(text, rules, MK, 2_500_000, 250_000, male_only=True) == []


def test_combined_match_male_only_keeps_male_job():
    rules = load_rules(CONFIG)
    text = "Cần gia sư dạy online cho sinh viên nam, học phí 3tr/tháng"
    assert combined_match(text, rules, MK, 2_500_000, 250_000, male_only=True)


def test_load_male_only_from_config():
    assert load_male_only(CONFIG) is True
