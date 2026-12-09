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
