# Smart Home gia đình — Tổng quan hệ thống

Hệ thống này dùng để theo dõi và điều khiển các thiết bị trong **một gia đình**
(khoảng mười tài khoản). Đây không phải mô hình nhiều hộ gia đình: mọi tài
khoản hợp lệ cùng xem được trạng thái nhà và điều khiển quạt/đèn.

## 1. Thành phần và đường đi dữ liệu

```text
ESP32 / STM32 --MQTT hoặc Modbus--> Raspberry Pi gateway --MQTTS--> VPS Mosquitto <--> FastAPI
                                                                                         ^
                                                                                         |
                                                                            Frontend --REST/WebSocket
```

- `Device_Esp32/`, `Device_Stm32/`: firmware của thiết bị.
- `gateway-pi/`: đọc Modbus, thực thi lệnh relay và phát telemetry MQTT.
- `node-red/`: các luật tự động hiện có, ví dụ bật/tắt quạt theo nhiệt độ.
- `backend-fastapi/`: đăng nhập, API, database, MQTT broker và WebSocket.
- `frontend/`: dashboard trình duyệt.

Khi người dùng bấm bật quạt/đèn, lệnh đi theo đường:

```text
Frontend -> FastAPI -> VPS Mosquitto -> Gateway/Node-RED -> Modbus coil
```

Lệnh HTTP trả `202 Accepted` chỉ nói rằng backend đã nhận và publish MQTT.
Dashboard chỉ coi relay đã đổi trạng thái khi gateway đọc lại coil Modbus và
gửi telemetry `actuators.fan` hoặc `actuators.light` về lại hệ thống.

## 2. Vai trò tài khoản

| Chức năng | Thành viên (`user`) | Quản trị (`admin`) |
| --- | :---: | :---: |
| Đăng nhập, xem realtime và trạng thái thiết bị | Có | Có |
| Bật/tắt quạt và đèn | Có | Có |
| Nhận dữ liệu WebSocket/cảnh báo mới | Có | Có |
| Xem lịch sử cảm biến | Không | Có |
| Tạo tài khoản và gán role | Không | Có |
| Thay đổi luật tự động/ngưỡng | Chưa có API | Chỉ admin khi được bổ sung |
| Xem audit log | Chưa có API | Chỉ admin khi được bổ sung |

API `GET /api/v1/sensors/history` đã yêu cầu role `admin`. Các API realtime,
danh sách thiết bị, cảm biến mới nhất và điều khiển vẫn dành cho mọi tài khoản
đã đăng nhập.

## 3. Quy tắc email và mật khẩu

Email là định danh **phân biệt chính xác chữ hoa/thường** trong cấu hình này.
Admin cần tạo đúng email mong muốn; người dùng phải nhập lại đúng chuỗi đó khi
đăng nhập. Ví dụ `Lan@example.com` và `lan@example.com` là hai định danh khác
nhau. Không có tự động `trim()` hoặc `lower()` khi login.

Mật khẩu luôn được băm ở backend, không lưu dạng văn bản thuần. Không đưa token,
mật khẩu MQTT hoặc private key vào Git, README, frontend hay log.

## 4. API chính

| API | Quyền | Mục đích |
| --- | --- | --- |
| `POST /api/v1/auth/login` | Public | Đăng nhập, nhận access/refresh token |
| `POST /api/v1/auth/change-password` | User/Admin | Đổi mật khẩu của chính mình, trả token mới |
| `GET /api/v1/devices` | User/Admin | Danh sách và trạng thái thiết bị |
| `GET /api/v1/sensors/latest` | User/Admin | Số đo gần nhất |
| `GET /api/v1/sensors/history` | Admin | Lịch sử; hỗ trợ `device_id` tùy chọn |
| `GET /api/v1/alerts` | User/Admin | Cảnh báo hiện có |
| `POST /api/v1/devices/{device_id}/control` | User/Admin | Điều khiển `fan` hoặc `light` |
| `WS /ws/telemetry` | User/Admin | Telemetry, cảnh báo, online/offline realtime |
| `GET/POST /api/v1/users` | Admin | Quản lý tài khoản |
| `PATCH /api/v1/users/{id}` | Admin | Đổi role hoặc khóa/mở tài khoản |
| `POST /api/v1/alerts/{id}/acknowledge` | Admin | Xác nhận đã xem cảnh báo |

Thiết bị offline bị từ chối điều khiển bằng HTTP `409`; frontend cũng khóa nút.
Điều này tránh một lệnh cũ được thực thi muộn khi gateway kết nối lại.

## 5. API quản trị đã có

Tất cả API dưới đây dùng header `Authorization: Bearer <access_token>`.

### User tự đổi mật khẩu

```http
POST /api/v1/auth/change-password
Content-Type: application/json

{
  "current_password": "MatKhauCu!123",
  "new_password": "MatKhauMoi!456"
}
```

Mật khẩu mới phải có ít nhất 8 ký tự và khác mật khẩu hiện tại. API trả về cặp
token mới. Mọi access token và refresh token cũ của tài khoản đó lập tức bị
vô hiệu hóa.

### Admin khóa/mở user hoặc đổi role

```http
PATCH /api/v1/users/7
Content-Type: application/json

{ "is_active": false }
```

Hoặc:

```json
{ "role": "admin" }
```

Chỉ gửi các trường cần thay đổi: `is_active` (`true`/`false`) và/hoặc `role`
(`user`/`admin`). Hệ thống không cho phép xóa quyền admin cuối cùng hoặc để
admin tự xóa quyền admin của chính mình. Khi role/trạng thái thay đổi, token
cũ của user đó bị vô hiệu hóa.

### Admin xác nhận cảnh báo

```http
POST /api/v1/alerts/42/acknowledge
```

Lệnh này chỉ đánh dấu cảnh báo `42` là đã được đọc (`acknowledged: true`). Nó
không tắt thiết bị, không xóa cảnh báo và không coi sự cố đã được xử lý.

> Lưu ý khi cập nhật: token cũ chưa có `token_version` sẽ không còn hợp lệ.
> Mọi người chỉ cần đăng nhập lại một lần sau khi backend mới được triển khai.

## 6. Việc nên làm tiếp

1. Thêm timeout xác nhận lệnh: nếu sau khoảng 15 giây không có telemetry coil,
   dashboard hiển thị `timed_out` và cho phép thử lại.
2. Thêm `command_id` và audit log cho lệnh điều khiển: biết ai đã bấm gì, lúc
   nào, và gateway có xác nhận hay không.
3. Thêm API quản lý automation rule cho admin, sau đó chuyển các ngưỡng cố định
   trong Node-RED sang cấu hình có kiểm tra dữ liệu đầu vào.
4. Thêm API acknowledge/resolve cảnh báo cho admin. `acknowledge` chỉ xác nhận
   đã đọc cảnh báo; không tự xóa lỗi hoặc thay đổi trạng thái thiết bị.

## 7. Chạy nhanh

Xem hướng dẫn chi tiết theo từng thành phần:

- [Backend FastAPI](backend-fastapi/README.md)
- [Frontend dashboard](frontend/README.md)
- [Raspberry Pi gateway](gateway-pi/README.md)

Frontend:

```powershell
cd frontend
npm.cmd install
npm.cmd run dev
```

Backend cần cấu hình `backend-fastapi/.env` trước khi chạy Docker Compose. Không
chia sẻ file `.env` hoặc các private key trong thư mục `certs/`.
