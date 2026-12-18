import os
import logging
from dataclasses import dataclass
from dotenv import load_dotenv

load_dotenv()

LOG = logging.getLogger(__name__)

@dataclass
class AppConfig:
    telegram_token: str
    telegram_chat_id: str
    zalo_oa_access_token: str
    poll_interval_seconds: int
    chrome_user_data_dir: str
    min_scan_delay: float
    max_scan_delay: float
    selenium_headless: bool
    keyword_file: str
    # Các tuỳ chọn tiết kiệm RAM (có mặc định để giữ tương thích)
    disable_images: bool = True
    restart_every_minutes: int = 180
    visited_max: int = 5000
    # Quét sâu: mở từng nhóm có tin mới để đọc đầy đủ nội dung (thay vì chỉ preview)
    deep_scan: bool = True
    deep_scan_max_chats: int = 15
    bubbles_per_chat: int = 10
    # Chạy bền trên PC
    keep_awake: bool = True          # chống Windows tự ngủ khi bot đang chạy
    startup_alert: bool = True       # gửi Telegram khi bot khởi động
    heartbeat_hours: float = 12.0    # gửi "bot còn sống" mỗi X giờ (0 = tắt)


def load_config() -> AppConfig:
    telegram_token = os.getenv("TELEGRAM_TOKEN")
    telegram_chat_id = os.getenv("TELEGRAM_CHAT_ID")
    zalo_oa_access_token = os.getenv("ZALO_OA_ACCESS_TOKEN", "")

    if not telegram_token or not telegram_chat_id:
        LOG.error("TELEGRAM_TOKEN and TELEGRAM_CHAT_ID must be set in .env")
        raise RuntimeError("TELEGRAM_TOKEN and TELEGRAM_CHAT_ID must be set")

    if not zalo_oa_access_token:
        LOG.warning("ZALO_OA_ACCESS_TOKEN not set. API polling path may fail unless it is set.")

    try:
        poll_interval = int(os.getenv("POLL_INTERVAL_SECONDS", "30"))
    except ValueError:
        poll_interval = 30

    chrome_user_data_dir = os.getenv("CHROME_USER_DATA_DIR", "")
    min_delay = float(os.getenv("MIN_SCAN_DELAY", "8"))
    max_delay = float(os.getenv("MAX_SCAN_DELAY", "15"))
    selenium_headless = os.getenv("SELENIUM_HEADLESS", "false").strip().lower() in ("1", "true", "yes")
    keyword_file = os.getenv("KEYWORD_FILE", "keyword_config.json")

    disable_images = os.getenv("DISABLE_IMAGES", "true").strip().lower() in ("1", "true", "yes")

    try:
        restart_every_minutes = int(os.getenv("RESTART_EVERY_MINUTES", "180"))
    except ValueError:
        restart_every_minutes = 180

    try:
        visited_max = int(os.getenv("VISITED_MAX", "5000"))
    except ValueError:
        visited_max = 5000
    if visited_max < 100:
        visited_max = 100

    deep_scan = os.getenv("DEEP_SCAN", "true").strip().lower() in ("1", "true", "yes")

    try:
        deep_scan_max_chats = int(os.getenv("DEEP_SCAN_MAX_CHATS", "15"))
    except ValueError:
        deep_scan_max_chats = 15
    if deep_scan_max_chats < 1:
        deep_scan_max_chats = 1

    try:
        bubbles_per_chat = int(os.getenv("BUBBLES_PER_CHAT", "10"))
    except ValueError:
        bubbles_per_chat = 10
    if bubbles_per_chat < 1:
        bubbles_per_chat = 1

    keep_awake = os.getenv("KEEP_AWAKE", "true").strip().lower() in ("1", "true", "yes")
    startup_alert = os.getenv("STARTUP_ALERT", "true").strip().lower() in ("1", "true", "yes")

    try:
        heartbeat_hours = float(os.getenv("HEARTBEAT_HOURS", "12"))
    except ValueError:
        heartbeat_hours = 12.0
    if heartbeat_hours < 0:
        heartbeat_hours = 0.0

    return AppConfig(
        telegram_token=telegram_token,
        telegram_chat_id=telegram_chat_id,
        zalo_oa_access_token=zalo_oa_access_token,
        poll_interval_seconds=poll_interval,
        chrome_user_data_dir=chrome_user_data_dir,
        min_scan_delay=min_delay,
        max_scan_delay=max_delay,
        selenium_headless=selenium_headless,
        keyword_file=keyword_file,
        disable_images=disable_images,
        restart_every_minutes=restart_every_minutes,
        visited_max=visited_max,
        deep_scan=deep_scan,
        deep_scan_max_chats=deep_scan_max_chats,
        bubbles_per_chat=bubbles_per_chat,
        keep_awake=keep_awake,
        startup_alert=startup_alert,
        heartbeat_hours=heartbeat_hours,
    )
