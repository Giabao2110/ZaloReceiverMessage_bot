import sys
from config import load_config
from telegram_utils import send_telegram_message

if sys.platform == "win32":
    try:
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")
    except Exception:
        pass

try:
    # Bước 1: Đọc thông tin Token và Chat ID từ file .env của bạn
    config = load_config()
    
    print("Đang cấu hình... Chuẩn bị gửi tin nhắn test...")
    
    # Bước 2: Gửi tin nhắn qua Telegram
    thong_bao = "✅ Alo! Bot Zalo Monitor đã kết nối thành công với Telegram của Bảo nhé!"
    ket_qua = send_telegram_message(config, thong_bao)
    
    print("Thành công! Hãy kiểm tra điện thoại của bạn.")
    
except Exception as e:
    print(f"❌ Lỗi rồi: {e}")
    print("Hãy kiểm tra lại xem file .env đã điền đúng TELEGRAM_TOKEN và TELEGRAM_CHAT_ID chưa nhé.")