from config import AppConfig
import telegram_commands as tc
from telegram_commands import (BotRuntime, format_status, format_uptime,
                               handle_command, process_commands)


def make_config(chat_id="123"):
    return AppConfig(
        telegram_token="token",
        telegram_chat_id=chat_id,
        zalo_oa_access_token="",
        poll_interval_seconds=30,
        chrome_user_data_dir="",
        min_scan_delay=8,
        max_scan_delay=15,
        selenium_headless=False,
        keyword_file="keyword_config.json",
    )


def capture_replies(monkeypatch):
    """Thay send_reply bằng hàm thu lại nội dung phản hồi (không gọi mạng)."""
    sent = []
    monkeypatch.setattr(tc, "send_reply", lambda cfg, text: sent.append(text))
    return sent


def test_format_uptime():
    assert format_uptime(0) == "0 phút"
    assert format_uptime(90) == "1 phút"
    assert format_uptime(3600) == "1 giờ 0 phút"
    assert format_uptime(90000) == "1 ngày 1 giờ 0 phút"


def test_format_status_running_vs_paused():
    state = BotRuntime(cycle_count=5, alert_count=2, logged_in=True)
    running = format_status(state)
    assert "▶️ Đang quét" in running
    assert "✅ Đã đăng nhập" in running
    assert "Số vòng đã quét: 5" in running
    assert "Cảnh báo đã gửi: 2" in running

    state.paused = True
    state.logged_in = False
    paused = format_status(state)
    assert "⏸️ Đang tạm dừng" in paused
    assert "❌ Chưa đăng nhập" in paused


def test_handle_command_pause_resume(monkeypatch):
    sent = capture_replies(monkeypatch)
    cfg = make_config()
    state = BotRuntime()

    handle_command(cfg, state, "/pause")
    assert state.paused is True

    handle_command(cfg, state, "/resume")
    assert state.paused is False
    assert len(sent) == 2


def test_handle_command_scan_clears_pause(monkeypatch):
    capture_replies(monkeypatch)
    cfg = make_config()
    state = BotRuntime(paused=True)

    handle_command(cfg, state, "/scan")
    assert state.scan_now is True
    assert state.paused is False


def test_handle_command_status_and_help(monkeypatch):
    sent = capture_replies(monkeypatch)
    cfg = make_config()
    state = BotRuntime()

    handle_command(cfg, state, "/status")
    assert "Trạng thái bot" in sent[-1]

    handle_command(cfg, state, "/help")
    assert "/status" in sent[-1] and "/scan" in sent[-1]


def test_handle_command_unknown_shows_help(monkeypatch):
    sent = capture_replies(monkeypatch)
    cfg = make_config()
    handle_command(cfg, BotRuntime(), "/batluong")
    assert "Không hiểu lệnh" in sent[-1]


def test_handle_command_strips_botname(monkeypatch):
    capture_replies(monkeypatch)
    cfg = make_config()
    state = BotRuntime()
    handle_command(cfg, state, "/pause@ZaloGiaSuBot")
    assert state.paused is True


def test_process_commands_ignores_other_chat(monkeypatch):
    sent = capture_replies(monkeypatch)
    cfg = make_config(chat_id="123")
    state = BotRuntime()

    monkeypatch.setattr(tc, "fetch_updates", lambda cfg, offset: [
        {"update_id": 10, "message": {"text": "/pause", "chat": {"id": 999}}},
    ])

    process_commands(cfg, state)
    assert state.paused is False          # lệnh từ chat lạ bị bỏ qua
    assert state.last_update_id == 10     # vẫn ghi nhận offset để không lặp lại
    assert sent == []


def test_process_commands_handles_authorized_chat(monkeypatch):
    capture_replies(monkeypatch)
    cfg = make_config(chat_id="123")
    state = BotRuntime()

    monkeypatch.setattr(tc, "fetch_updates", lambda cfg, offset: [
        {"update_id": 42, "message": {"text": "/pause", "chat": {"id": 123}}},
    ])

    process_commands(cfg, state)
    assert state.paused is True
    assert state.last_update_id == 42
