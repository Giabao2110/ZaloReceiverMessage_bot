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
from telegram_commands import (BotRuntime, prime_offset, process_commands,
                               send_filter_reply, wait_with_commands)
from config import AppConfig
from job_filter import (classify_mode, combined_match, content_tokens,
                        is_duplicate_job, is_excluded_group,
                        load_excluded_groups, load_male_only,
                        load_mode_markers, load_salary_thresholds,
                        match_rules)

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


def repair_corrupt_profile_files(user_path: Path) -> None:
    """Xóa các file JSON cấu hình bị rỗng/hỏng trong profile Chrome.

    Khi máy ngủ/crash/mất điện làm Chrome tắt đột ngột, các file như
    'Preferences' có thể bị cắt cụt còn 0 byte. Lúc đó Chrome báo
    'cannot parse internal JSON template: EOF...' và không tạo được session,
    khiến bot kẹt vòng lặp khởi động lại. Các file này được Chrome tự tạo lại
    với giá trị mặc định, và KHÔNG chứa phiên đăng nhập (đăng nhập nằm trong
    Cookies / Local Storage / IndexedDB), nên xóa đi là an toàn.
    """
    candidates = [
        user_path / "Local State",
        user_path / "Default" / "Preferences",
        user_path / "Default" / "Secure Preferences",
    ]
    for cfg_file in candidates:
        if not cfg_file.exists():
            continue
        corrupt = False
        try:
            if cfg_file.stat().st_size == 0:
                corrupt = True
            else:
                with cfg_file.open("r", encoding="utf-8") as fh:
                    json.load(fh)
        except (OSError, ValueError):
            corrupt = True
        if corrupt:
            try:
                cfg_file.unlink()
                LOG.warning("Đã xóa file cấu hình hỏng trong profile (Chrome sẽ tạo lại): %s",
                            cfg_file.name)
            except OSError as exc:
                LOG.warning("Không xóa được file cấu hình hỏng %s: %s", cfg_file.name, exc)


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

    # Tự sửa profile nếu file cấu hình JSON bị hỏng do tắt máy đột ngột
    repair_corrupt_profile_files(user_path)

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
    """Đọc danh sách hội thoại bên trái của Zalo Web.

    Mỗi hàng ``div.msg-item`` là một hội thoại, gồm tên nhóm/đoạn chat, nội dung
    xem trước của tin mới nhất và thời gian. Trả về list các bộ
    ``(mã_định_danh, tên_đoạn_chat, nội_dung, thời_gian)``.
    """
    results: List[Tuple[str, str, str, str]] = []

    try:
        rows = driver.find_elements(By.CSS_SELECTOR, "div.msg-item")
        count = 0
        for row in rows[:60]:
            try:
                # Tên đoạn chat / nhóm
                try:
                    chat_name = row.find_element(By.CSS_SELECTOR, ".conv-item-title__name").text.strip()
                except (NoSuchElementException, StaleElementReferenceException):
                    chat_name = ""

                # Nội dung xem trước (tên người gửi + đầu tin nhắn)
                snippet = ""
                for sel in (".z-conv-message__preview-message",
                            ".conv-item-body__main",
                            ".conv-item-body"):
                    try:
                        snippet = row.find_element(By.CSS_SELECTOR, sel).text.strip()
                        if snippet:
                            break
                    except (NoSuchElementException, StaleElementReferenceException):
                        continue

                if not snippet:
                    continue

                # Thời gian tin mới nhất
                try:
                    time_str = row.find_element(By.CSS_SELECTOR, ".preview-time").text.strip() or "N/A"
                except (NoSuchElementException, StaleElementReferenceException):
                    time_str = "N/A"

                mid = (row.get_attribute("data-id")
                       or row.get_attribute("anim-data-id")
                       or str(hash(chat_name + snippet)))
                results.append((mid, chat_name or "[không rõ đoạn chat]", snippet, time_str))
                count += 1
            except (NoSuchElementException, StaleElementReferenceException):
                continue

        if count:
            LOG.info("Đọc %d hội thoại từ danh sách", count)
        else:
            LOG.warning("Không đọc được hội thoại nào (có thể Zalo đã đổi giao diện).")
    except Exception:
        LOG.exception("Lỗi đọc danh sách hội thoại")

    return results


# --- Quét sâu: mở từng nhóm để đọc toàn bộ nội dung tin ---

OPEN_CHAT_TITLE_SELECTOR = ".threadChat__title"
CHAT_BUBBLE_SELECTOR = ".chat-message"


def split_message_segments(text: str, min_len: int = 15) -> List[str]:
    """Tách nội dung một bong bóng chat thành từng tin/bài riêng.

    Zalo gộp nhiều bài đăng trong một bong bóng, ngăn nhau bằng dòng trống.
    Cũng bỏ dòng giờ cuối kiểu "12:50". Chỉ giữ đoạn đủ dài để tránh nhiễu.
    """
    segments: List[str] = []
    for seg in re.split(r"\n\s*\n", text or ""):
        seg = re.sub(r"\n?\s*\d{1,2}:\d{2}\s*$", "", seg.strip()).strip()
        if len(seg) >= min_len:
            segments.append(seg)
    return segments


def get_open_chat_title(driver) -> str:
    """Lấy tên nhóm/đoạn chat đang mở từ thanh tiêu đề."""
    try:
        txt = driver.find_element(By.CSS_SELECTOR, OPEN_CHAT_TITLE_SELECTOR).text.strip()
        if txt:
            return txt.split("\n")[0].strip()
    except (NoSuchElementException, StaleElementReferenceException, WebDriverException):
        pass
    return ""


def read_open_chat_segments(driver, max_bubbles: int = 10) -> List[str]:
    """Đọc nội dung đầy đủ của các tin gần nhất trong đoạn chat đang mở."""
    segments: List[str] = []
    try:
        bubbles = driver.find_elements(By.CSS_SELECTOR, CHAT_BUBBLE_SELECTOR)
    except WebDriverException:
        return segments
    for bubble in bubbles[-max_bubbles:]:
        try:
            txt = bubble.text.strip()
        except StaleElementReferenceException:
            continue
        if txt:
            segments.extend(split_message_segments(txt))
    return segments


def open_conversation(driver, mid: str) -> bool:
    """Bấm mở một hội thoại trong danh sách theo mã định danh (data-id)."""
    try:
        for row in driver.find_elements(By.CSS_SELECTOR, "div.msg-item"):
            try:
                rid = row.get_attribute("data-id") or row.get_attribute("anim-data-id") or ""
            except StaleElementReferenceException:
                continue
            if rid == mid:
                try:
                    driver.execute_script("arguments[0].scrollIntoView({block: 'center'});", row)
                    row.click()
                    time.sleep(2.5)
                    return True
                except (StaleElementReferenceException, WebDriverException):
                    return False
    except WebDriverException:
        pass
    return False


def scan_deep(driver, rules, cfg: AppConfig, visited: Set[str],
              last_preview: Dict[str, str],
              alerted_tokens: Optional[List[Set[str]]] = None,
              excluded: Optional[List[str]] = None,
              markers: Optional[Dict[str, List[str]]] = None,
              month_min: int = 0, session_min: int = 0,
              male_only: bool = False
              ) -> List[Tuple[str, str, str, List[Dict[str, Any]]]]:
    """Mở từng nhóm vừa có tin mới (trong 24h) và đọc đầy đủ để khớp luật.

    Trả về list ``(tên_đoạn_chat, nội_dung, thời_gian, các_luật_khớp)`` cần cảnh báo.
    Cập nhật ``visited`` (đã xử lý) và ``last_preview`` (preview đã quét) tại chỗ.
    Nếu truyền ``alerted_tokens``, bỏ qua job có nội dung trùng (gần đúng) với
    một job đã báo trước đó, dù xuất hiện ở nhóm khác.
    """
    alerts: List[Tuple[str, str, str, List[Dict[str, Any]]]] = []

    rows = collect_recent_messages(driver)[: cfg.deep_scan_max_chats]
    preview_now = {mid: snippet for mid, _name, snippet, _t in rows}

    excluded = excluded or []
    to_open = [
        (mid, name, time_str)
        for mid, name, snippet, time_str in rows
        if is_within_24h(time_str) and last_preview.get(mid) != snippet
        and not is_excluded_group(name, excluded)
    ]
    if to_open:
        LOG.info("Quét sâu: %d nhóm có tin mới trong 24h cần mở", len(to_open))

    for mid, name, time_str in to_open:
        if not open_conversation(driver, mid):
            LOG.debug("Không mở được nhóm: %s", name)
            continue

        open_title = get_open_chat_title(driver) or name
        segments = read_open_chat_segments(driver, cfg.bubbles_per_chat)

        for seg in segments:
            key = f"{mid}|{hash(seg)}"
            if key in visited:
                continue
            visited.add(key)
            matched = combined_match(seg, rules, markers, month_min, session_min, male_only)
            if matched:
                if alerted_tokens is not None and is_duplicate_job(seg, alerted_tokens):
                    LOG.info("Bỏ qua job trùng nội dung (đã báo trước đó): %s", open_title)
                    continue
                if alerted_tokens is not None:
                    alerted_tokens.append(set(content_tokens(seg)))
                alerts.append((open_title, seg, time_str, matched))

        last_preview[mid] = preview_now.get(mid, "")

    return alerts


def _norm_title(s: str) -> str:
    """Chuẩn hóa tên nhóm để so khớp (bỏ khoảng trắng thừa, về chữ thường)."""
    return " ".join((s or "").split()).lower()


def scan_filter_mode(driver, cfg: AppConfig, mode: str,
                     markers: Dict[str, List[str]],
                     excluded: Optional[List[str]] = None
                     ) -> List[Tuple[str, str, str]]:
    """Mở các nhóm có tin trong 24h, lọc riêng lớp ``mode`` ('online'/'offline').

    Trả về list ``(tên_nhóm, nội_dung, thời_gian)`` các lớp khớp hình thức học.
    Có kiểm tra tên nhóm đang mở khớp với nhóm định mở để tránh đọc nhầm khi
    một nhóm spam liên tục nhảy lên đầu danh sách.
    """
    results: List[Tuple[str, str, str]] = []
    seen_segs: Set[str] = set()

    excluded = excluded or []
    rows = collect_recent_messages(driver)[: cfg.deep_scan_max_chats]
    to_open = [(mid, name, t) for mid, name, _snip, t in rows
               if is_within_24h(t) and not is_excluded_group(name, excluded)]
    LOG.info("Lọc %s: mở %d nhóm có tin trong 24h", mode, len(to_open))

    for mid, name, time_str in to_open:
        if not open_conversation(driver, mid):
            continue

        open_title = get_open_chat_title(driver)
        # Nếu mở nhầm sang nhóm khác (do danh sách xáo trộn), bỏ qua để khỏi
        # gán nội dung sai tên nhóm.
        if open_title and name and _norm_title(open_title) != _norm_title(name):
            LOG.debug("Bỏ qua: mở nhầm '%s' trong khi cần '%s'", open_title, name)
            continue
        title = open_title or name

        for seg in read_open_chat_segments(driver, cfg.bubbles_per_chat):
            if seg in seen_segs:
                continue
            seen_segs.add(seg)
            if classify_mode(seg, markers) == mode:
                results.append((title, seg, time_str))

    LOG.info("Lọc %s xong: tìm thấy %d lớp", mode, len(results))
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


# Số job gần nhất giữ lại để so khớp chống trùng (giới hạn chi phí so khớp).
ALERTED_MAX = 500


def load_alerted() -> List[Set[str]]:
    """Đọc tập token của các job ĐÃ báo trước đó (để chống trùng nội dung)."""
    try:
        if os.path.exists("alerted.json"):
            with open("alerted.json", "r", encoding="utf-8") as f:
                data = json.load(f)
            return [set(item) for item in data if isinstance(item, list)]
    except Exception as exc:
        LOG.error("Failed to load alerted jobs: %s", exc)
    return []


def save_alerted(alerted: List[Set[str]]):
    try:
        with open("alerted.json", "w", encoding="utf-8") as f:
            json.dump([sorted(s) for s in alerted[-ALERTED_MAX:]], f, ensure_ascii=False)
    except Exception as exc:
        LOG.error("Failed to save alerted jobs: %s", exc)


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


def prevent_sleep(enable: bool = True) -> bool:
    """Chống Windows tự ngủ khi bot đang chạy (hệ thống vẫn thức, màn hình vẫn tắt được).

    Lưu ý: chỉ chặn ngủ do rảnh. Với laptop, đóng nắp có thể vẫn ngủ trừ khi
    đặt 'Khi đóng nắp' = Không làm gì trong Power Options.
    """
    if sys.platform != "win32":
        return False
    try:
        import ctypes
        ES_CONTINUOUS = 0x80000000
        ES_SYSTEM_REQUIRED = 0x00000001
        flags = (ES_CONTINUOUS | ES_SYSTEM_REQUIRED) if enable else ES_CONTINUOUS
        ctypes.windll.kernel32.SetThreadExecutionState(flags)
        return True
    except Exception as exc:
        LOG.debug("Không đặt được chống ngủ: %s", exc)
        return False


def heartbeat_due(last_ts: float, now_ts: float, hours: float) -> bool:
    """Đã đến lúc gửi tin 'bot còn sống' chưa."""
    if hours <= 0:
        return False
    return (now_ts - last_ts) >= hours * 3600


def notify(cfg: AppConfig, text: str) -> None:
    """Gửi tin trạng thái qua Telegram, nuốt lỗi để không làm sập vòng lặp."""
    try:
        send_telegram_message(cfg, text, parse_mode=None)
    except Exception as exc:
        LOG.warning("Không gửi được thông báo Telegram: %s", exc)


def run_loop(cfg: AppConfig, keywords: Set[str], rules: Optional[List[Dict[str, Any]]] = None):
    visited = load_visited()
    alerted_tokens = load_alerted()  # job đã báo (chống trùng theo nội dung)
    driver = build_webdriver(cfg)

    restart_seconds = max(0, cfg.restart_every_minutes) * 60
    last_start = time.time()
    last_preview: Dict[str, str] = {}

    last_heartbeat = time.time()
    state = BotRuntime()
    # Dấu hiệu phân loại lớp online/offline cho lệnh /online, /offline.
    mode_markers = load_mode_markers(cfg.keyword_file)
    # Danh sách nhóm bỏ qua khi quét (vd nhóm spam).
    excluded_groups = load_excluded_groups(cfg.keyword_file)
    if excluded_groups:
        LOG.info("Bỏ qua %d nhóm khi quét: %s", len(excluded_groups), excluded_groups)
    # Ngưỡng lương cao cho luật 'job tiềm năng' (bất kể khu vực).
    sal_month, sal_session = load_salary_thresholds(cfg.keyword_file)
    LOG.info("Ngưỡng lương cao: >= %dđ/tháng hoặc >= %dđ/buổi", sal_month, sal_session)
    # Chỉ nhận job cho nam (bỏ tin chỉ tuyển nữ).
    male_only = load_male_only(cfg.keyword_file)
    LOG.info("Chỉ nhận job cho nam: %s", male_only)
    # Bỏ qua các lệnh Telegram cũ tồn đọng trước khi bot khởi động.
    prime_offset(cfg, state)

    try:
        state.logged_in = ensure_logged_in(driver)

        if cfg.keep_awake and prevent_sleep(True):
            LOG.info("Đã bật chống ngủ cho hệ thống (keep awake).")

        if cfg.startup_alert:
            mode = "quét sâu" if (rules and cfg.deep_scan) else ("từ khóa" if not rules else "preview")
            notify(cfg, f"✅ Bot gia sư đã khởi động và đang theo dõi Zalo ({mode}, trong 24h).\n"
                        f"Gõ /help để xem các lệnh điều khiển.")

        while True:
            try:
                if cfg.keep_awake:
                    prevent_sleep(True)  # giữ lại cờ chống ngủ mỗi vòng cho chắc

                # Xử lý lệnh điều khiển gửi từ Telegram (/status, /scan, /pause...).
                process_commands(cfg, state)

                # Khởi động lại Chrome định kỳ để giải phóng RAM tích tụ theo thời gian.
                if restart_seconds and (time.time() - last_start) >= restart_seconds:
                    LOG.info("Khởi động lại Chrome sau %d phút để giải phóng RAM", cfg.restart_every_minutes)
                    try:
                        driver.quit()
                    except Exception:
                        pass
                    driver = build_webdriver(cfg)
                    state.logged_in = ensure_logged_in(driver)
                    last_start = time.time()

                # Đang tạm dừng và không có yêu cầu quét ngay -> bỏ qua vòng quét này.
                if state.paused and not state.scan_now:
                    pass
                else:
                    state.scan_now = False
                    requested_filter = state.filter_request
                    state.filter_request = None
                    state.cycle_count += 1

                    #driver.refresh()
                    time.sleep(1) # + random.uniform(0.5, 1.5))

                    current_time_str = datetime.datetime.now().strftime("%d/%m/%Y %H:%M:%S")

                    if requested_filter in ("online", "offline"):
                        # Lệnh /online hoặc /offline: lọc và trả danh sách lớp trong 24h.
                        found = scan_filter_mode(driver, cfg, requested_filter, mode_markers,
                                                 excluded_groups)
                        send_filter_reply(cfg, requested_filter, found)
                    elif rules and cfg.deep_scan:
                        # Quét sâu: mở từng nhóm có tin mới, đọc đầy đủ nội dung rồi khớp luật.
                        alerts = scan_deep(driver, rules, cfg, visited, last_preview,
                                           alerted_tokens, excluded_groups,
                                           mode_markers, sal_month, sal_session,
                                           male_only)
                        for open_title, seg, time_str, matched in alerts:
                            label = " + ".join(m["name"] for m in matched)
                            terms: List[str] = []
                            for m in matched:
                                terms.extend(m["matched"])
                            send_job_alert(cfg, label, terms, open_title, seg,
                                           time_str, current_time_str)
                        state.alert_count += len(alerts)
                        LOG.info("Quét sâu xong: %d cảnh báo mới", len(alerts))
                    else:
                        # Chế độ nhẹ: chỉ đọc nội dung xem trước ở danh sách.
                        messages = collect_recent_messages(driver)
                        LOG.info("Candidate messages fetched: %d", len(messages))
                        for mid, chat_name, snippet, time_str in messages:
                            if not is_within_24h(time_str):
                                continue
                            if is_excluded_group(chat_name, excluded_groups):
                                continue

                            key = f"{mid}|{snippet[:128]}"
                            if key in visited:
                                continue

                            visited.add(key)

                            if rules:
                                matched = combined_match(snippet, rules, mode_markers,
                                                         sal_month, sal_session, male_only)
                                if matched:
                                    if is_duplicate_job(snippet, alerted_tokens):
                                        LOG.info("Bỏ qua job trùng nội dung: %s", chat_name)
                                        continue
                                    alerted_tokens.append(set(content_tokens(snippet)))
                                    label = " + ".join(m["name"] for m in matched)
                                    terms = []
                                    for m in matched:
                                        terms.extend(m["matched"])
                                    send_job_alert(cfg, label, terms, chat_name, snippet,
                                                   time_str, current_time_str)
                                    state.alert_count += 1
                            else:
                                for kw in keywords:
                                    if kw in snippet.lower():
                                        send_job_alert(cfg, "Từ khóa", [kw], chat_name, snippet,
                                                       time_str, current_time_str)
                                        state.alert_count += 1
                                        break

                    state.last_scan_ts = time.time()

                    if len(visited) > cfg.visited_max:
                        visited = set(list(visited)[-cfg.visited_max:])

                    if len(alerted_tokens) > ALERTED_MAX:
                        alerted_tokens = alerted_tokens[-ALERTED_MAX:]

                    save_visited(visited)
                    save_alerted(alerted_tokens)

                if heartbeat_due(last_heartbeat, time.time(), cfg.heartbeat_hours):
                    notify(cfg, f"💓 Bot vẫn đang chạy. Đã quét {state.cycle_count} vòng, "
                                f"gửi {state.alert_count} cảnh báo tính tới giờ.")
                    last_heartbeat = time.time()

            except (WebDriverException, requests.RequestException) as exc:
                LOG.exception("Temporary Selenium/request error")
                time.sleep(random.uniform(10, 20))
            except Exception:
                LOG.exception("Lỗi không mong đợi trong vòng lặp, sẽ thử lại")
                time.sleep(random.uniform(10, 20))

            delay = random.uniform(cfg.min_scan_delay, cfg.max_scan_delay)
            LOG.info("Sleeping for %.1f seconds", delay)
            # Vẫn lắng nghe lệnh Telegram trong lúc chờ; trả về sớm nếu có /scan.
            wait_with_commands(cfg, state, delay)

    finally:
        if cfg.keep_awake:
            prevent_sleep(False)  # bỏ cờ chống ngủ, trả hệ thống về bình thường
        if cfg.startup_alert:
            notify(cfg, "⚠️ Bot gia sư đã dừng vòng theo dõi.")
        LOG.info("Closing WebDriver")
        driver.quit()
