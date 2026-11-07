# Kiểm Tra Pin Điện Thoại (DocPinIOS)

Kiểm tra sức khoẻ pin **iPhone, iPad và điện thoại Android** qua cáp USB.

## Cách dùng (cho mọi người)
1. Copy file **`KiemTraPin.exe`** sang máy tính cần dùng. Chỉ cần đúng 1 file này, không phải cài Python hay ADB.
2. Mở `KiemTraPin.exe`, cắm điện thoại bằng cáp USB:
   - **iPhone / iPad**: mở khoá màn hình, bấm **Tin cậy** (Trust).
   - **Android**: chỉ cần làm một lần cho mỗi máy:
     1. Cài đặt → Thông tin điện thoại → chạm **7 lần** vào **Số hiệu bản tạo** (Build number). Trên Samsung: Thông tin phần mềm → Số hiệu bản tạo. Trên Xiaomi: chạm vào Phiên bản MIUI/HyperOS.
     2. Vào **Tuỳ chọn nhà phát triển** → bật **Gỡ lỗi USB**.
     3. Cắm cáp → bấm **Cho phép** khi điện thoại hỏi. Nên tích "Luôn cho phép từ máy tính này".
3. Kết quả hiện tự động. Cắm thêm máy khác thì máy đó tự xuất hiện ở danh sách bên trái.

Riêng iPhone, máy tính cần có **Apple Devices** (Microsoft Store) hoặc **iTunes**. Nếu chưa có, ứng dụng sẽ báo và có nút tải về.

Mỗi lần đọc, ứng dụng lưu báo cáo `.txt` và dữ liệu gốc `.json` vào thư mục `reports\`, nằm cạnh file exe.

## Ý nghĩa đánh giá
| Mức | Khi nào |
|---|---|
| **TỐT** | Dung lượng ≥ 85%, chưa có dấu hiệu bất thường |
| **CẦN THEO DÕI** | Dung lượng 80–85%, chu kỳ cao, điện áp sạc bị hạ (iPhone), pin nóng, số liệu bất thường |
| **NÊN THAY PIN** | Dung lượng dưới 80%, chu kỳ vượt mức thiết kế (iPhone), hoặc Android báo pin hỏng |

### iPhone / iPad
- Chu kỳ thiết kế: iPhone 14 trở về trước là 500 chu kỳ. iPhone 15 trở lên và iPad là 1000 chu kỳ.
- **Dung lượng lớn hơn thiết kế** thường là pin thay thế không chính hãng. Khi đó vòng tròn hiển thị dấu "?".
- **Trần điện áp sạc bị hạ**: iOS chủ động giảm điện áp sạc vì pin chai, nên máy sạc không đầy.
- Một số bản iOS mới (từ iOS 26/27) không cung cấp nhiệt độ pin qua USB.

### Android
Mỗi hãng cho đọc một kiểu dữ liệu. Ứng dụng tự lấy nguồn tốt nhất có được và ghi rõ **nguồn số liệu** trên màn hình:
1. **Chỉ số SOH do hãng cung cấp**, ví dụ Samsung.
2. **Bộ đo pin**: dung lượng đầy hiện tại so với thiết kế, và số chu kỳ sạc.
3. **Thống kê Android**: dung lượng mà hệ thống "học" được qua các lần sạc.

- **Dung lượng thiết kế lấy từ danh sách hãng công bố**, không dùng số máy tự khai báo, vì số này thường sai (ví dụ Redmi 10C khai báo 4146 mAh, trong khi Xiaomi công bố 5000 mAh). Danh sách hiện có **706 dòng máy, phủ 1.881 mã máy** của Samsung, Xiaomi/Redmi/POCO, OPPO/realme/OnePlus, vivo, Google Pixel và một số hãng khác. Mỗi dòng có link nguồn, hiện ngay trên màn hình ("Nguồn: … ↗").
- Máy **chưa có trong danh sách** được đánh giá "CHƯA ĐỦ DỮ LIỆU". Ứng dụng hiện mã máy và có nút sao chép để gửi bổ sung.
- Điện thoại **cắm vào nhưng chưa bật Gỡ lỗi USB** vẫn được nhận ra, kèm hướng dẫn bật theo từng hãng.
- Ứng dụng **kiểm tra chéo** dung lượng thật bằng bộ đếm sạc của Android (lượng điện đang có chia cho % pin).
- Không có số liệu sức khoẻ thì đánh giá là **CHƯA ĐỦ DỮ LIỆU**, không tự kết luận "TỐT".
- Chu kỳ sạc so với **mức tham khảo 800 chu kỳ**. Thực tế mỗi hãng công bố từ 500 đến hơn 1000 chu kỳ.
- Một số máy (đặc biệt Android 14 trở lên, khi hãng chặn quyền đọc) chỉ cho đọc mức pin, nhiệt độ và tình trạng cơ bản. Khi đó ứng dụng ghi "Máy này không cung cấp".

**Sức khoẻ pin** luôn là số **ước tính**, có thể lệch vài % so với số hiển thị trong Cài đặt của điện thoại.

## Dành cho người phát triển
| File | Vai trò |
|---|---|
| `pin_core.py` | Đọc pin iPhone/iPad (pymobiledevice3), phân tích, lưu báo cáo |
| `android_core.py` | Đọc pin Android qua `adb` (dumpsys battery, sysfs, batterystats) |
| `app_gui.py` | Ứng dụng giao diện (Tkinter) |
| `doc_pin.py` + `DocPin.bat` | Bản dòng lệnh (`DocPin.bat --once` để chạy 1 lần) |
| `build_exe.bat` | Đóng gói lại `KiemTraPin.exe`, kèm adb |
| `make_icon.py` | Tạo `icon.ico` |

### Danh sách dung lượng pin (Android)
- `data/pin_hang/*.csv`: bảng tự tổng hợp, có các cột `brand,name,capacity_mah,source_type,source_url,note`. Trong đó `name` phải **trùng tên trong danh sách Google Play** (`data/google_play_devices.json`, lấy từ supported_devices.csv của Google qua github.com/bsthen/device-models).
- **Bổ sung máy:** thêm dòng vào CSV (có link nguồn), chạy `.venv\Scripts\python.exe tools\build_battery_db.py`. Script báo các dòng sai tên hoặc trùng mà khác số. Sau đó build lại exe.
- Có thể cập nhật mà không build lại: đặt file `data\battery_db.json` mới cạnh `KiemTraPin.exe`. Ứng dụng ưu tiên dùng file này.
- `source_type`: `official` (trang của hãng), `gsmarena`, hoặc `other`. Các dòng không phải `official` nên được ưu tiên đối chiếu lại.

- Khi build cần có `adb.exe` trên máy: cài bằng `winget install Google.PlatformTools`, hoặc giải nén Platform-Tools vào `.\platform-tools\`.
- Chạy giao diện từ mã nguồn: `.venv\Scripts\python.exe app_gui.py`
- Khi đóng, ứng dụng chỉ tắt adb server nếu chính nó đã bật server đó. Server của Android Studio hay công cụ khác đang chạy sẽ không bị ảnh hưởng.
