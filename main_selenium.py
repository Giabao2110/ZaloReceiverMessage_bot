import logging
import sys

if sys.platform == "win32":
    try:
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")
    except Exception:
        pass

from config import load_config
from zalo_selenium import load_keywords, run_loop
from job_filter import load_rules


def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")

    config = load_config()
    keyword_set = load_keywords(config.keyword_file)
    rules = load_rules(config.keyword_file)

    if rules:
        names = ", ".join(r.get("name", "(không tên)") for r in rules)
        logging.info("Chạy theo bộ luật (%d luật): %s", len(rules), names)
    elif keyword_set:
        logging.info("Chạy theo từ khóa đơn lẻ (%d từ khóa)", len(keyword_set))
    else:
        logging.warning("Không có luật lẫn từ khóa; sẽ không gửi cảnh báo nào cho tới khi cấu hình.")

    try:
        run_loop(config, keyword_set, rules)
    except Exception:
        logging.exception("Fatal error in Selenium monitor")


if __name__ == "__main__":
    main()
