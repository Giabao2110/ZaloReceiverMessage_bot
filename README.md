# ZaloReceiverMessage_bot

Zalo Web keyword monitor + Telegram alert bot.

## Kiến trúc (Architecture)

- Primary architecture: Selenium-based UI monitoring (`main_selenium.py`).
- Legacy/experimental support: Zalo OA API polling (`main_api.py`).
- Starter script: `main.py` là stub hướng dẫn, không tự chạy logic chính.

### Lý do chọn Selenium làm chính

- Thực tế Zalo không cho phép truy cập nhiều endpoint realtime qua API mở.
- Selenium giám sát giao diện web (chat.zalo.me) phù hợp với yêu cầu giám sát keyword realtime.
- API path giữ cho codebase có tham khảo, bài học và so sánh, tránh xóa hoàn toàn.

## Yêu cầu

- Python 3.10+
- `selenium`, `webdriver-manager`, `requests`, `python-dotenv`
- Chrome bản tương thích với webdriver.

## Cài đặt

1. Clone repo:

   ```bash
   git clone https://github.com/Giabao2110/ZaloReceiverMessage_bot.git
   cd ZaloReceiverMessage_bot/zalo_monitor
   ```

2. Tạo môi trường ảo và cài module:

   ```bash
   python -m venv venv
   venv\Scripts\activate
   pip install -r requirements.txt
   ```

3. Tạo và cấu hình `.env` (tham khảo `.env.example`):

   ```ini
   TELEGRAM_TOKEN=your_telegram_bot_token_here
   TELEGRAM_CHAT_ID=your_telegram_chat_id_here
   CHROME_USER_DATA_DIR=C:\Users\<username>\AppData\Local\Google\Chrome\User Data\zalo-monitor-profile
   MIN_SCAN_DELAY=8
   MAX_SCAN_DELAY=15
   SELENIUM_HEADLESS=false
   KEYWORD_FILE=keyword_config.json
   ```

4. Cấu hình `keyword_config.json` (xem phần "Bộ luật lọc tin" bên dưới).

## Bộ luật lọc tin (keyword_config.json)

Bot hỗ trợ hai chế độ lọc, cùng khai báo trong `keyword_config.json`:

- `keywords`: chế độ cũ, khớp từ khóa đơn lẻ (chỉ dùng khi KHÔNG có `rules`).
- `rules`: chế độ bộ luật theo tổ hợp điều kiện. Khi có `rules`, bot ưu tiên dùng chế độ này.

Cách hoạt động của một luật:

- Mỗi luật có `all_of` gồm nhiều NHÓM điều kiện. Tin khớp luật khi thỏa **tất cả** các nhóm (AND).
- Trong một nhóm chỉ cần khớp **một** cụm là đủ (OR).
- Một tin được báo nếu khớp **bất kỳ** luật nào.

Các loại nhóm:

| Khóa | Ý nghĩa |
|---|---|
| `any` | Khớp nếu văn bản chứa bất kỳ cụm nào (so khớp chuỗi con, giữ nguyên dấu tiếng Việt). |
| `any_word` | Khớp theo ranh giới từ, dùng cho cụm ngắn dễ dính chữ khác (ví dụ `quận 1` không dính `quận 10`). |
| `none_of` | Nhóm loại trừ: chỉ thỏa khi văn bản **không** chứa cụm nào (ví dụ tách tin offline khỏi tin online). |

Hai luật mặc định đang cấu hình sẵn:

1. **Online cho sinh viên / gia sư tốt nghiệp**: có dấu hiệu dạy online **và** nhắc tới sinh viên hoặc đã tốt nghiệp.
2. **Offline cho sinh viên nam gần Bình Thạnh**: ở Bình Thạnh / Phú Nhuận / Gò Vấp / Thủ Đức / Quận 1, **và** có sinh viên, **và** ghi rõ yêu cầu nam, **và** không phải lớp online.

Muốn chỉnh phạm vi khu vực, danh sách từ chỉ giới tính, hay thêm luật mới, chỉ cần sửa `keyword_config.json`; không cần đổi mã nguồn.

## Chạy (Primary)

```bash
venv\Scripts\activate
python main_selenium.py
```

## Chạy (Legacy API)

```bash
venv\Scripts\activate
python main_api.py
```

## Giải thích các tệp entrypoint

- `main.py`: stub nằm ở root, góp phần chuyển hướng và giảm nhầm lẫn khi đọc
- `main_selenium.py`: luồng chính được khuyến nghị (Selenium)
- `main_api.py`: luồng polling API (legacy/experimental)

## Kiểm tra sau khi chạy

- `system.log` chứa log Selenium
- Telegram should receive message alerts when keyword appear in Zalo chat

## Tiết kiệm RAM

Phần tốn RAM nhất là tiến trình Chrome do Selenium mở (không phải mã Python). Các tuỳ chọn trong `.env`:

| Biến | Mặc định | Ý nghĩa |
|---|---|---|
| `DISABLE_IMAGES` | `true` | Tắt tải ảnh trong Chrome. Tin nhắn vẫn hiển thị văn bản đầy đủ nên không ảnh hưởng việc quét từ khóa, nhưng giảm đáng kể RAM và băng thông. |
| `RESTART_EVERY_MINUTES` | `180` | Tự khởi động lại Chrome sau mỗi khoảng này để giải phóng RAM tích tụ khi chạy dài ngày. Đặt `0` để tắt. Vì dùng profile cố định nên lần đăng nhập lại không cần quét QR. |
| `VISITED_MAX` | `5000` | Số khóa tin đã xử lý giữ trong bộ nhớ và `visited.json`. Giảm xuống (ví dụ `2000`) để nhẹ hơn nữa. |

Ngoài ra bot đã bật sẵn các cờ Chrome giảm bộ nhớ (`--disable-gpu`, tắt dịch vụ nền, giới hạn tiến trình renderer...) và dùng chiến lược tải trang `eager`.

Muốn tối thiểu RAM nhất: sau khi đã đăng nhập Zalo một lần (profile đã lưu), đặt `SELENIUM_HEADLESS=true` để chạy Chrome không giao diện — đây là mức tiết kiệm lớn nhất. Chỉ cần tắt headless (`false`) khi phải quét lại QR.

## Quét sâu (đọc đầy đủ nội dung)

Nội dung xem trước ở cột danh sách bị Zalo cắt ngắn nên không đủ để khớp các tiêu chí chi tiết (khu vực, "sinh viên nam", online/offline). Khi bật quét sâu, bot sẽ mở từng nhóm vừa có tin mới trong 24h, đọc đầy đủ các tin gần nhất rồi mới khớp luật. Cảnh báo Telegram kèm tên nhóm và nội dung đầy đủ.

| Biến | Mặc định | Ý nghĩa |
|---|---|---|
| `DEEP_SCAN` | `true` | Bật quét sâu. Đặt `false` để chỉ đọc nội dung xem trước (nhẹ, nhanh hơn nhưng khớp kém chính xác). |
| `DEEP_SCAN_MAX_CHATS` | `15` | Số hội thoại ở đầu danh sách được xét mỗi vòng. |
| `BUBBLES_PER_CHAT` | `10` | Số tin gần nhất đọc trong mỗi nhóm khi mở. |

Lưu ý: mở một nhóm sẽ đánh dấu các tin ở đó là đã đọc trên Zalo của bạn. Bot chỉ mở lại một nhóm khi nhóm đó có tin mới (nội dung xem trước thay đổi), nên không mở lặp lại không cần thiết.

## Chạy bền trên PC (không bị chết âm thầm)

Trước đây bot có thể dừng khi máy tự ngủ ban đêm. Các cải tiến:

| Biến | Mặc định | Ý nghĩa |
|---|---|---|
| `KEEP_AWAKE` | `true` | Chống Windows tự ngủ khi bot đang chạy (màn hình vẫn tắt được). Với laptop, nếu **đóng nắp** vẫn ngủ thì đặt "Khi đóng nắp = Không làm gì" trong Power Options. |
| `STARTUP_ALERT` | `true` | Gửi Telegram khi bot khởi động và khi dừng — để bạn biết bot còn sống. |
| `HEARTBEAT_HOURS` | `12` | Cứ mỗi X giờ gửi một tin "bot vẫn đang chạy" kèm số vòng đã quét. Đặt `0` để tắt. |

**Tự khởi động lại khi crash** — chạy bằng watchdog thay vì gọi python trực tiếp:

```powershell
powershell -ExecutionPolicy Bypass -File .\run_bot.ps1
```

`run_bot.ps1` sẽ tự bật lại bot mỗi khi nó thoát (crash, Chrome lỗi...). Nhờ `STARTUP_ALERT`, mỗi lần bật lại bạn sẽ nhận một tin Telegram.

**Tự chạy khi mở máy** — đăng ký một lần (không cần quyền admin):

```powershell
powershell -ExecutionPolicy Bypass -File .\setup_autostart.ps1
```

Lệnh này tạo shortcut trong thư mục Startup của Windows để watchdog tự bật khi bạn đăng nhập. Muốn gỡ: chạy lại với `-Remove`.

> Lưu ý: Zalo Web chỉ cho 1 phiên; nếu bật headless sau khi đã đăng nhập một lần (`SELENIUM_HEADLESS=true`) thì bot chạy nền gọn, không chiếm cửa sổ.

## Lưu ý

- Nếu dùng headless, test ở đầu bằng `false` trước.
- Kiểm tra quyền và đợi Chrome load xong khi tự động mở.
câu lệnh để chạy: .\venv\Scripts\python.exe main_selenium.py
