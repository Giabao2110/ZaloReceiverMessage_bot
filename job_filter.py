"""Bộ luật lọc tin tuyển gia sư đọc từ Zalo.

Ý tưởng: thay vì chỉ khớp một từ khóa đơn lẻ, ta mô tả từng loại job
bằng một "luật" gồm nhiều NHÓM điều kiện. Một tin khớp luật khi thỏa
TẤT CẢ các nhóm của luật đó (AND giữa các nhóm). Trong một nhóm, chỉ cần
khớp MỘT cụm từ là đủ (OR trong nhóm). Một tin được báo nếu khớp BẤT KỲ
luật nào.

Cấu hình đặt trong keyword_config.json, ví dụ::

    {
      "rules": [
        {
          "name": "Online cho sinh viên / gia sư tốt nghiệp",
          "all_of": [
            {"any": ["online", "trực tuyến"]},
            {"any": ["sinh viên", "tốt nghiệp"]}
          ]
        }
      ]
    }

Mỗi nhóm dùng đúng một trong các khóa sau:

- ``any``:      khớp nếu văn bản CHỨA bất kỳ cụm nào (so khớp chuỗi con,
                không phân biệt hoa thường, GIỮ NGUYÊN dấu tiếng Việt để
                tránh nhầm "nam" với "năm").
- ``any_word``: khớp theo ranh giới từ, dùng cho từ ngắn dễ dính chữ khác.
- ``none_of``:  nhóm loại trừ — chỉ thỏa khi văn bản KHÔNG chứa cụm nào
                trong danh sách (ví dụ để tách tin offline khỏi tin online).
"""

import json
import logging
import re
from pathlib import Path
from typing import Any, Dict, List, Optional

LOG = logging.getLogger(__name__)


def _group_matches(group: Dict[str, Any], text_low: str) -> Optional[List[str]]:
    """Kiểm tra một nhóm điều kiện.

    Trả về danh sách cụm đã khớp nếu nhóm THỎA (có thể là danh sách rỗng
    với nhóm ``none_of``), hoặc ``None`` nếu nhóm KHÔNG thỏa.
    """
    if "any" in group:
        hits = [p for p in group["any"] if p and p.lower() in text_low]
        return hits or None

    if "any_word" in group:
        hits = []
        for w in group["any_word"]:
            if w and re.search(r"\b" + re.escape(w.lower()) + r"\b", text_low):
                hits.append(w)
        return hits or None

    if "none_of" in group:
        forbidden = [p for p in group["none_of"] if p and p.lower() in text_low]
        return None if forbidden else []

    # Nhóm rỗng hoặc không hợp lệ: coi như thỏa nhưng không đóng góp cụm nào.
    LOG.debug("Nhóm điều kiện không hợp lệ, bỏ qua: %s", group)
    return []


def match_rules(text: str, rules: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Trả về danh sách luật khớp với ``text``.

    Mỗi phần tử là ``{"name": <tên luật>, "matched": [<các cụm khớp>]}``.
    Danh sách rỗng nghĩa là không có luật nào khớp.
    """
    text_low = (text or "").lower()
    results: List[Dict[str, Any]] = []

    for rule in rules:
        groups = rule.get("all_of") or []
        if not groups:
            continue

        all_hits: List[str] = []
        satisfied = True
        for group in groups:
            hits = _group_matches(group, text_low)
            if hits is None:
                satisfied = False
                break
            all_hits.extend(hits)

        if satisfied:
            # Khử trùng lặp nhưng giữ thứ tự xuất hiện.
            seen = set()
            unique_hits = []
            for h in all_hits:
                if h not in seen:
                    seen.add(h)
                    unique_hits.append(h)
            results.append({"name": rule.get("name", "(không tên)"), "matched": unique_hits})

    return results


# --- Phân loại nhanh lớp Online / Offline cho lệnh /online, /offline ---

# Dấu hiệu mặc định; có thể ghi đè bằng khối "mode_markers" trong keyword_config.json.
DEFAULT_MODE_MARKERS: Dict[str, List[str]] = {
    "online": [
        "online", "trực tuyến", "truc tuyen", "dạy online", "học online",
        "dạy trực tuyến", "qua mạng", "qua zoom", "zoom", "google meet",
        "ms teams", "qua zalo", "qua skype", "skype", "qua video call",
    ],
    "offline": [
        "offline", "tại nhà", "dạy tại nhà", "đến nhà", "tại trung tâm",
        "địa chỉ", "đ/c", "gần nhà", "khu vực", "quận", "phường", "đường",
        "bình thạnh", "phú nhuận", "gò vấp", "thủ đức", "tân bình", "tân phú",
        "bình tân", "nhà hs", "nhà học sinh",
    ],
    # Chỉ xét những đoạn trông giống tin tuyển lớp để bớt nhiễu (phải chứa ít
    # nhất một trong các cụm này). Để rỗng nếu muốn tắt bộ lọc này.
    "class": [
        "lớp", "dạy", "gia sư", "học sinh", "kèm", "môn", "lương", "buổi",
    ],
}


def load_mode_markers(keyword_file: str) -> Dict[str, List[str]]:
    """Đọc dấu hiệu online/offline/class từ cấu hình, dùng mặc định nếu thiếu."""
    markers: Dict[str, List[str]] = {k: list(v) for k, v in DEFAULT_MODE_MARKERS.items()}
    path = Path(keyword_file)
    if not path.exists():
        return markers
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return markers
    custom = data.get("mode_markers")
    if isinstance(custom, dict):
        for key in ("online", "offline", "class"):
            vals = custom.get(key)
            if isinstance(vals, list):
                markers[key] = [str(v).lower() for v in vals if str(v).strip()]
    return markers


def classify_mode(text: str, markers: Dict[str, List[str]]) -> Optional[str]:
    """Phân loại một đoạn tin thành 'online' hoặc 'offline'.

    Trả ``None`` nếu đoạn không giống tin tuyển lớp, hoặc không có dấu hiệu
    hình thức học nào. Nếu một tin vừa có dấu online vừa có địa chỉ (dạng
    'online/offline'), ưu tiên xếp vào 'online'.
    """
    low = (text or "").lower()
    class_markers = markers.get("class") or []
    if class_markers and not any(m in low for m in class_markers):
        return None
    if any(m in low for m in markers.get("online", [])):
        return "online"
    if any(m in low for m in markers.get("offline", [])):
        return "offline"
    return None


def load_rules(keyword_file: str) -> List[Dict[str, Any]]:
    """Đọc danh sách luật từ file JSON cấu hình. Lỗi -> trả danh sách rỗng."""
    path = Path(keyword_file)
    if not path.exists():
        LOG.warning("Không tìm thấy file cấu hình %s", path)
        return []

    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        LOG.error("Lỗi đọc JSON cấu hình %s: %s", path, exc)
        return []

    rules = data.get("rules", [])
    if not isinstance(rules, list):
        LOG.error("Trường 'rules' trong %s phải là một danh sách", path)
        return []

    return rules
