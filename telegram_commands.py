"""Nhận và xử lý lệnh điều khiển bot gửi từ Telegram.

Cho phép chủ nhân (chat_id trong .env) điều khiển bot từ xa bằng các lệnh:
    /status  – xem trạng thái bot
    /scan    – quét ngay lập tức
    /pause   – tạm dừng quét
    /resume  – tiếp tục quét
    /help    – hiện trợ giúp

Module chỉ dùng Telegram Bot API (getUpdates/sendMessage) nên rất nhẹ và
không phụ thuộc Selenium. Vòng lặp quét gọi ``process_commands`` định kỳ.
"""

import logging
import time
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

import requests

from config import AppConfig
from telegram_utils import send_telegram_message

LOG = logging.getLogger(__name__)

HELP_TEXT = (
    "🤖 Lệnh điều khiển bot gia sư:\n"
    "/status — Xem trạng thái bot\n"
    "/scan — Quét ngay lập tức\n"
    "/online — Liệt kê lớp ONLINE trong 24h\n"
    "/offline — Liệt kê lớp OFFLINE trong 24h\n"
    "/pause — Tạm dừng quét\n"
    "/resume — Tiếp tục quét\n"
    "/help — Hiện trợ giúp này"
)

# Giới hạn Telegram cho một tin nhắn là 4096 ký tự; chừa biên an toàn.
TELEGRAM_MAX_CHARS = 3900


@dataclass
class BotRuntime:
    """Trạng thái runtime của bot, chia sẻ giữa vòng quét và bộ xử lý lệnh."""

    started_at: float = field(default_factory=time.time)
    cycle_count: int = 0          # số vòng quét đã chạy
    alert_count: int = 0          # số cảnh báo job đã gửi
    paused: bool = False          # đang tạm dừng quét?
    scan_now: bool = False        # có yêu cầu quét ngay?
    filter_request: Optional[str] = None  # yêu cầu lọc 'online'/'offline' (một lần)
    logged_in: bool = False       # đã đăng nhập Zalo Web?
    last_scan_ts: float = 0.0     # thời điểm quét gần nhất
    last_update_id: int = 0       # update_id Telegram đã xử lý gần nhất


def fetch_updates(cfg: AppConfig, offset: int, timeout: int = 0) -> List[Dict[str, Any]]:
    """Lấy các cập nhật (tin nhắn lệnh) mới từ Telegram, không chặn vòng lặp."""
    if not cfg.telegram_token:
        return []
    url = f"https://api.telegram.org/bot{cfg.telegram_token}/getUpdates"
    params: Dict[str, Any] = {
        "offset": offset,
        "timeout": timeout,
        "allowed_updates": ["message"],
    }
    try:
        resp = requests.get(url, params=params, timeout=timeout + 15)
        resp.raise_for_status()
        data = resp.json()
    except (requests.RequestException, ValueError) as exc:
        LOG.debug("Không lấy được updates Telegram: %s", exc)
        return []
    if not data.get("ok"):
        return []
    return data.get("result", [])


def prime_offset(cfg: AppConfig, state: BotRuntime) -> None:
    """Bỏ qua các lệnh cũ tồn đọng trước khi bot khởi động.

    Gọi getUpdates với offset=-1 chỉ lấy update mới nhất, rồi ghi nhận
    update_id của nó. Nhờ vậy bot không chạy lại các lệnh đã gửi từ trước.
    """
    for upd in fetch_updates(cfg, offset=-1):
        state.last_update_id = max(state.last_update_id, int(upd.get("update_id", 0)))


def format_uptime(seconds: float) -> str:
    seconds = int(max(0, seconds))
    days, rem = divmod(seconds, 86400)
    hours, rem = divmod(rem, 3600)
    minutes, _ = divmod(rem, 60)
    parts: List[str] = []
    if days:
        parts.append(f"{days} ngày")
    if hours:
        parts.append(f"{hours} giờ")
    parts.append(f"{minutes} phút")
    return " ".join(parts)


def format_status(state: BotRuntime) -> str:
    trang_thai = "⏸️ Đang tạm dừng" if state.paused else "▶️ Đang quét"
    dang_nhap = "✅ Đã đăng nhập" if state.logged_in else "❌ Chưa đăng nhập"
    if state.last_scan_ts:
        last = time.strftime("%d/%m %H:%M:%S", time.localtime(state.last_scan_ts))
    else:
        last = "(chưa quét lần nào)"
    return (
        "📊 Trạng thái bot gia sư\n"
        f"• {trang_thai}\n"
        f"• Zalo: {dang_nhap}\n"
        f"• Số vòng đã quét: {state.cycle_count}\n"
        f"• Cảnh báo đã gửi: {state.alert_count}\n"
        f"• Lần quét gần nhất: {last}\n"
        f"• Thời gian chạy: {format_uptime(time.time() - state.started_at)}"
    )


def send_reply(cfg: AppConfig, text: str) -> None:
    """Gửi phản hồi lệnh, nuốt lỗi để không làm sập vòng lặp quét."""
    try:
        send_telegram_message(cfg, text, parse_mode=None)
    except Exception as exc:  # noqa: BLE001 - phản hồi lệnh không được phép làm sập bot
        LOG.warning("Không gửi được phản hồi lệnh Telegram: %s", exc)


def handle_command(cfg: AppConfig, state: BotRuntime, text: str) -> None:
    """Thực thi một lệnh dạng văn bản và phản hồi lại người dùng."""
    # Lấy từ đầu tiên, bỏ dấu "/" và phần "@tên_bot" (có khi Telegram tự thêm).
    cmd = text.strip().split()[0].lstrip("/").split("@")[0].lower()

    if cmd == "status":
        send_reply(cfg, format_status(state))
    elif cmd == "scan":
        state.scan_now = True
        state.paused = False
        send_reply(cfg, "🔍 Đã nhận lệnh quét ngay. Đang quét...")
    elif cmd in ("online", "offline"):
        state.filter_request = cmd
        state.scan_now = True
        state.paused = False
        nhan = "🌐 ONLINE" if cmd == "online" else "🏠 OFFLINE"
        send_reply(cfg, f"{nhan} — Đang lọc các lớp trong 24h gần đây, chờ chút nhé...")
    elif cmd == "pause":
        state.paused = True
        send_reply(cfg, "⏸️ Đã tạm dừng quét. Gõ /resume để tiếp tục.")
    elif cmd == "resume":
        state.paused = False
        send_reply(cfg, "▶️ Đã tiếp tục quét.")
    elif cmd in ("help", "start"):
        send_reply(cfg, HELP_TEXT)
    else:
        send_reply(cfg, f"❓ Không hiểu lệnh: {text}\n\n{HELP_TEXT}")


def format_filter_results(mode: str,
                          results: List[Tuple[str, str, str]],
                          limit: int = 12,
                          preview_chars: int = 220) -> str:
    """Soạn danh sách lớp đã lọc để gửi về Telegram.

    ``results`` là list ``(tên_nhóm, nội_dung, thời_gian)``. ``mode`` là
    'online' hoặc 'offline'.
    """
    icon = "🌐" if mode == "online" else "🏠"
    label = "ONLINE" if mode == "online" else "OFFLINE"

    if not results:
        return f"{icon} Không tìm thấy lớp {label} nào trong 24h gần đây."

    lines = [f"{icon} Lớp {label} trong 24h gần đây ({len(results)} lớp):\n"]
    for i, (chat_name, seg, time_str) in enumerate(results[:limit], 1):
        preview = " ".join((seg or "").split())
        if len(preview) > preview_chars:
            preview = preview[:preview_chars].rstrip() + "…"
        lines.append(f"{i}. [{chat_name}] ({time_str})\n{preview}\n")
    if len(results) > limit:
        lines.append(f"… và {len(results) - limit} lớp nữa (gõ lại lệnh để xem tiếp).")
    return "\n".join(lines)


def _split_for_telegram(text: str, limit: int = TELEGRAM_MAX_CHARS) -> List[str]:
    """Cắt văn bản dài thành nhiều đoạn <= ``limit`` ký tự, ưu tiên cắt ở xuống dòng."""
    if len(text) <= limit:
        return [text]
    chunks: List[str] = []
    rest = text
    while len(rest) > limit:
        cut = rest.rfind("\n", 0, limit)
        if cut <= 0:
            cut = limit
        chunks.append(rest[:cut].rstrip())
        rest = rest[cut:].lstrip("\n")
    if rest:
        chunks.append(rest)
    return chunks


def send_filter_reply(cfg: AppConfig, mode: str,
                      results: List[Tuple[str, str, str]]) -> None:
    """Định dạng kết quả lọc rồi gửi về Telegram, tự chia nhỏ nếu quá dài."""
    text = format_filter_results(mode, results)
    for chunk in _split_for_telegram(text):
        send_reply(cfg, chunk)


def process_commands(cfg: AppConfig, state: BotRuntime) -> None:
    """Lấy các lệnh mới từ Telegram và xử lý; chỉ nhận lệnh từ đúng chủ nhân."""
    updates = fetch_updates(cfg, state.last_update_id + 1)
    for upd in updates:
        state.last_update_id = max(state.last_update_id, int(upd.get("update_id", 0)))
        msg = upd.get("message") or {}
        text = (msg.get("text") or "").strip()
        if not text:
            continue
        chat_id = str((msg.get("chat") or {}).get("id", ""))
        if str(cfg.telegram_chat_id) != chat_id:
            LOG.warning("Bỏ qua lệnh Telegram từ chat lạ: %s", chat_id)
            continue
        LOG.info("Nhận lệnh Telegram: %s", text)
        handle_command(cfg, state, text)


def wait_with_commands(cfg: AppConfig, state: BotRuntime,
                       seconds: float, poll_step: float = 3.0) -> None:
    """Ngủ ``seconds`` giây nhưng vẫn kiểm tra lệnh mỗi ``poll_step`` giây.

    Trả về sớm nếu có lệnh /scan yêu cầu quét ngay, giúp lệnh phản hồi nhanh.
    """
    end = time.time() + max(0.0, seconds)
    while time.time() < end:
        step = min(poll_step, end - time.time())
        if step > 0:
            time.sleep(step)
        try:
            process_commands(cfg, state)
        except Exception as exc:  # noqa: BLE001
            LOG.debug("Lỗi xử lý lệnh Telegram trong lúc chờ: %s", exc)
        if state.scan_now:
            return
