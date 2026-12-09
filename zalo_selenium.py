import datetime
import json
import logging
import os
import platform
import random
import re
import sys
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

if sys.platform == "win32":
    try:
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")
    except Exception:
        pass

import requests
from selenium import webdriver
from selenium.common.exceptions import (NoSuchElementException,
                                        StaleElementReferenceException,
                                        WebDriverException)
from selenium.webdriver.chrome.options import Options
from selenium.webdriver.chrome.service import Service
from selenium.webdriver.common.by import By
from webdriver_manager.chrome import ChromeDriverManager

from telegram_utils import send_telegram_message
from config import AppConfig
from job_filter import match_rules

LOG = logging.getLogger(__name__)


def get_default_profile_dir() -> str:
    if platform.system() == "Windows":
        return str(Path(os.environ.get("LOCALAPPDATA", "")) / "ZaloMonitorProfile")
    if platform.system() == "Darwin":
        return str(Path.home() / "Library/Application Support/ZaloMonitorProfile")
    return str(Path.home() / ".config/zalo-monitor-profile")


def load_keywords(keyword_file: str) -> Set[str]:
    path = Path(keyword_file)
    if not path.exists():
        LOG.warning("Keyword file %s not found. No keywords loaded.", path)
        return set()

    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        keywords = data.get("keywords", [])
        return {kw.strip().lower() for kw in keywords if isinstance(kw, str) and kw.strip()}
    except json.JSONDecodeError as exc:
        LOG.error("Keyword file parse error: %s", exc)
        return set()


def build_webdriver(cfg: AppConfig):
    options = Options()
    user_data = cfg.chrome_user_data_dir or get_default_profile_dir()
    user_path = Path(user_data)

    # Dọn dẹp file lock cũ nếu có và không bị tiến trình khác giữ
    for lock_candidate in [user_path / "lockfile", user_path / "Default" / "LOCK"]:
        if lock_candidate.exists():
            try:
                lock_candidate.unlink()
                LOG.info("Đã dọn dẹp file lock cũ: %s", lock_candidate)
            except OSError:
                LOG.warning("File %s đang bị chiếm dụng bởi tiến trình Chrome khác.", lock_candidate.name)

    options.add_argument(f"--user-data-dir={user_data}")
    options.add_argument("--remote-debugging-port=0")
    options.add_argument("--no-sandbox")
    options.add_argument("--disable-dev-shm-usage")
    options.add_argument("--disable-blink-features=AutomationControlled")
    options.add_argument("--disable-extensions")
    options.add_argument("--start-maximized")

    # --- Cờ giảm RAM/overhead (an toàn với việc quét văn bản) ---
    options.add_argument("--disable-gpu")
    options.add_argument("--disable-software-rasterizer")
    options.add_argument("--disable-background-networking")
    options.add_argument("--disable-default-apps")
    options.add_argument("--disable-sync")
    options.add_argument("--disable-translate")
    options.add_argument("--disable-component-update")
    options.add_argument("--no-first-run")
    options.add_argument("--no-default-browser-check")
    options.add_argument("--mute-audio")
    options.add_argument("--renderer-process-limit=1")
    options.add_argument("--disable-features=Translate,MediaRouter,OptimizationHints")

    # Không chờ tải hết tài nguyên phụ (ảnh, script nền) -> phản hồi nhanh, ít bộ nhớ chờ.
    options.page_load_strategy = "eager"

    # Tắt tải ảnh: tin nhắn vẫn hiển thị văn bản đầy đủ nên không ảnh hưởng việc quét.
    if cfg.disable_images:
        options.add_argument("--blink-settings=imagesEnabled=false")
        LOG.info("Đã tắt tải ảnh để tiết kiệm RAM và băng thông")

    if cfg.selenium_headless:
        LOG.info("Selenium headless mode enabled")
        options.add_argument("--headless=new")

    try:
        driver = webdriver.Chrome(options=options)
        driver.set_page_load_timeout(60)
        return driver
    except Exception as exc:
        err_msg = str(exc)
        if "Chrome failed to start: crashed" in err_msg or "DevToolsActivePort" in err_msg:
            LOG.error(
                "❌ Chrome bị crash khi khởi động! Nguyên nhân thường do một tiến trình Chrome khác đang chạy và giữ thư mục profile (%s). "
                "Hãy đóng tất cả cửa sổ Chrome cũ hoặc kiểm tra Task Manager trước khi thử lại.",
                user_data
            )
            raise
        LOG.warning("Native Chrome driver launch failed (%s), falling back to ChromeDriverManager...", exc)
        try:
            service = Service(ChromeDriverManager().install())
            driver = webdriver.Chrome(service=service, options=options)
            driver.set_page_load_timeout(60)
            return driver
        except WebDriverException:
            LOG.exception("Failed to start Chrome WebDriver")
            raise


def ensure_logged_in(driver) -> bool:
    LOG.info("Mở https://chat.zalo.me/ để kiểm tra trạng thái đăng nhập...")
    driver.get("https://chat.zalo.me/")
    time.sleep(3)

    timeout = time.time() + 300  # Chờ tối đa 5 phút
    last_log_time = 0
    while time.time() < timeout:
        current = driver.current_url.lower()
        if "id.zalo.me" not in current and "chat.zalo.me" in current:
            chat_indicators = driver.find_elements(
                By.CSS_SELECTOR,
                "#conversationListId, #main-tab, .nav__tabs, div[class*='chat-item'], div[class*='conv-item'], div[class*='chatListItem']"
            )
            if chat_indicators:
                LOG.info("✅ Đã phát hiện đăng nhập Zalo Web thành công!")
                return True

        if time.time() - last_log_time >= 15:
            LOG.info("Vui lòng quét mã QR trên cửa sổ Chrome để đăng nhập Zalo Web...")
            last_log_time = time.time()

        time.sleep(2)

    LOG.warning("Hết thời gian chờ đăng nhập (5 phút).")
    return True


def is_within_24h(time_str: str) -> bool:
    """True nếu tin có nhãn thời gian nằm trong khoảng ~24 giờ gần đây.

    Nhãn thời gian của Zalo khá đa dạng ("vừa xong", "5 phút", "3 giờ",
    "Hôm qua", "09:30", "12/03"...). Hàm nhận diện tương đối, thiên về
    GIỮ LẠI tin gần đây hơn là bỏ sót.
    """
    if not time_str or time_str in ("N/A", "Hiện tại"):
        return True

    t = time_str.lower().strip()

    if any(x in t for x in ["giây", "phút", "vừa xong", "vừa mới"]):
        return True

    # "X giờ" trước -> trong 24h nếu X <= 24
    m = re.search(r"(\d+)\s*giờ", t)
    if m:
        return int(m.group(1)) <= 24

    # "X ngày" trước -> chỉ nhận trong vòng 1 ngày
    m = re.search(r"(\d+)\s*ngày", t)
    if m:
        return int(m.group(1)) <= 1

    # "Hôm qua" -> coi như trong khoảng ~1 ngày (thiên về giữ lại)
    if "hôm qua" in t:
        return True

    # Định dạng giờ trong ngày "HH:MM" (ví dụ 09:30, 23:05)
    m = re.search(r"\b(\d{1,2}):(\d{2})\b", t)
    if m:
        try:
            hh, mm = int(m.group(1)), int(m.group(2))
            now = datetime.datetime.now()
            msg_dt = now.replace(hour=hh, minute=mm, second=0, microsecond=0)
            if msg_dt > now:
                # Giờ "tương lai" trong hôm nay thực ra là của hôm qua.
                msg_dt -= datetime.timedelta(days=1)
            diff = (now - msg_dt).total_seconds()
            return 0 <= diff <= 24 * 3600 + 600
        except Exception:
            return True

    # Các nhãn ngày/thứ khác ("12/03", "Thứ Hai"...) -> cũ hơn 24h.
    return False


def collect_recent_messages(driver) -> List[Tuple[str, str, str, str]]:
    results = []

    # 1. Thu thập tin nhắn từ đoạn chat đang mở
    try:
        active_msgs = driver.find_elements(By.CSS_SELECTOR, "div[class*='msg'], div[class*='Message'], div[class*='bubble']")
        for el in active_msgs[-50:]:
            try:
                txt = el.text.strip()
                if txt:
                    msg_id = el.get_attribute("id") or el.get_attribute("data-id") or ""
                    key = f"active-{msg_id}-{hash(txt)}"
                    results.append((key, "[Đoạn chat đang mở]", txt, "Hiện tại"))
            except (NoSuchElementException, StaleElementReferenceException):
                continue
        if results:
            LOG.info("Đọc %d tin nhắn từ đoạn chat đang mở", len(results))
    except Exception as exc:
        LOG.debug("Lỗi đọc đoạn chat đang mở: %s", exc)

    # 2. Thu thập tin nhắn xem trước từ danh sách hội thoại bên trái
    try:
        message_elements = driver.find_elements(By.XPATH, "//div[contains(@class,'chat-item') or contains(@class,'conversation-item') or contains(@class,'chatListItem') or contains(@class,'chatItem')]")
        chat_list_count = 0
        for el in message_elements[:40]:
            try:
                snippet = ""
                sender = ""
                time_str = "N/A"
                try:
                    snippet = el.find_element(By.XPATH, ".//div[contains(@class,'last-message') or contains(@class,'snippet') or .//span[contains(@class,'message')]]").text.strip()
                except (NoSuchElementException, StaleElementReferenceException):
                    pass

                try:
                    sender = el.find_element(By.XPATH, ".//div[contains(@class,'title') or contains(@class,'name') or contains(@class,'chat-title') or contains(@class,'username')]").text.strip()
                except (NoSuchElementException, StaleElementReferenceException):
                    pass

                try:
                    time_str = el.find_element(By.XPATH, ".//*[contains(@class,'time') or contains(@class,'date')]").text.strip()
                except (NoSuchElementException, StaleElementReferenceException):
                    pass

                if snippet:
                    mid = el.get_attribute("data-id") or el.get_attribute("id") or f"{hash(sender + snippet)}"
                    results.append((mid, sender or "[chat list]", snippet, time_str))
                    chat_list_count += 1
            except (NoSuchElementException, StaleElementReferenceException):
                continue

        if chat_list_count:
            LOG.info("Đọc %d tin nhắn từ danh sách hội thoại", chat_list_count)
    except Exception as exc:
        LOG.exception("Lỗi đọc danh sách hội thoại")

    return results


def normalize_markdown(text: str) -> str:
    escape_chars = ['\\', '_', '*', '[', ']', '(', ')', '~', '`', '>', '#', '+', '-', '=', '|', '{', '}', '.', '!']
    for ch in escape_chars:
        text = text.replace(ch, f"\\{ch}")
    return text


def load_visited() -> Set[str]:
    try:
        if os.path.exists("visited.json"):
            with open("visited.json", "r", encoding="utf-8") as f:
                return set(json.load(f))
    except Exception as exc:
        LOG.error("Failed to load visited keys: %s", exc)
    return set()


def save_visited(visited: Set[str]):
    try:
        with open("visited.json", "w", encoding="utf-8") as f:
            json.dump(list(visited), f)
    except Exception as exc:
        LOG.error("Failed to save visited keys: %s", exc)


def send_job_alert(cfg: AppConfig, label: str, matched_terms: List[str],
                   chat_name: str, snippet: str, time_zalo: str, time_sys: str):
    """Gửi cảnh báo job lên Telegram. Ưu tiên MarkdownV2, lỗi thì gửi text thường."""
    terms = ", ".join(matched_terms) if matched_terms else "(không rõ)"

    msg_text = (
        f"🚨 *CÓ JOB MỚI\\!*\n"
        f"🏷️ *Loại:* {normalize_markdown(label)}\n"
        f"🔑 *Khớp:* {normalize_markdown(terms)}\n"
        f"👥 *Đoạn chat:* {normalize_markdown(chat_name)}\n"
        f"⏰ *Thời gian Zalo:* {normalize_markdown(time_zalo)}\n"
        f"🕒 *Giờ phát hiện:* {normalize_markdown(time_sys)}\n"
        f"💬 *Nội dung:* {normalize_markdown(snippet)}"
    )

    try:
        result = send_telegram_message(cfg, msg_text, parse_mode="MarkdownV2")
        LOG.info("Đã gửi cảnh báo (MarkdownV2): %s | response: %s", label, result)
        return result
    except Exception as send_err:
        LOG.warning("Gửi MarkdownV2 lỗi (%s). Thử lại dạng text thường...", send_err)
        plain_text = (
            f"🚨 CÓ JOB MỚI!\n"
            f"🏷️ Loại: {label}\n"
            f"🔑 Khớp: {terms}\n"
            f"👥 Đoạn chat: {chat_name}\n"
            f"⏰ Thời gian Zalo: {time_zalo}\n"
            f"🕒 Giờ phát hiện: {time_sys}\n"
            f"💬 Nội dung: {snippet}"
        )
        result = send_telegram_message(cfg, plain_text, parse_mode=None)
        LOG.info("Đã gửi cảnh báo (Plain): %s | response: %s", label, result)
        return result


def run_loop(cfg: AppConfig, keywords: Set[str], rules: Optional[List[Dict[str, Any]]] = None):
    visited = load_visited()
    driver = build_webdriver(cfg)

    restart_seconds = max(0, cfg.restart_every_minutes) * 60
    last_start = time.time()

    try:
        ensure_logged_in(driver)

        while True:
            try:
                # Khởi động lại Chrome định kỳ để giải phóng RAM tích tụ theo thời gian.
                if restart_seconds and (time.time() - last_start) >= restart_seconds:
                    LOG.info("Khởi động lại Chrome sau %d phút để giải phóng RAM", cfg.restart_every_minutes)
                    try:
                        driver.quit()
                    except Exception:
                        pass
                    driver = build_webdriver(cfg)
                    ensure_logged_in(driver)
                    last_start = time.time()

                #driver.refresh()
                time.sleep(1) # + random.uniform(0.5, 1.5))

                messages = collect_recent_messages(driver)
                LOG.info("Candidate messages fetched: %d", len(messages))

                current_time_str = datetime.datetime.now().strftime("%d/%m/%Y %H:%M:%S")

                for mid, chat_name, snippet, time_str in messages:
                    if not is_within_24h(time_str):
                        continue

                    key = f"{mid}|{snippet[:128]}"
                    if key in visited:
                        continue

                    visited.add(key)

                    if rules:
                        # Chế độ bộ luật: khớp theo tổ hợp điều kiện.
                        matched = match_rules(snippet, rules)
                        if matched:
                            label = " + ".join(m["name"] for m in matched)
                            terms: List[str] = []
                            for m in matched:
                                terms.extend(m["matched"])
                            send_job_alert(cfg, label, terms, chat_name, snippet,
                                           time_str, current_time_str)
                    else:
                        # Chế độ cũ: khớp từ khóa đơn lẻ.
                        for kw in keywords:
                            if kw in snippet.lower():
                                send_job_alert(cfg, "Từ khóa", [kw], chat_name, snippet,
                                               time_str, current_time_str)
                                break

                if len(visited) > cfg.visited_max:
                    visited = set(list(visited)[-cfg.visited_max:])

                save_visited(visited)

            except (WebDriverException, requests.RequestException) as exc:
                LOG.exception("Temporary Selenium/request error")
                time.sleep(random.uniform(10, 20))
            except Exception:
                LOG.exception("Lỗi không mong đợi trong vòng lặp, sẽ thử lại")
                time.sleep(random.uniform(10, 20))

            delay = random.uniform(cfg.min_scan_delay, cfg.max_scan_delay)
            LOG.info("Sleeping for %.1f seconds", delay)
            time.sleep(delay)

    finally:
        LOG.info("Closing WebDriver")
        driver.quit()
