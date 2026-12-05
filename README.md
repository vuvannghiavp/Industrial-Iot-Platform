# Smart Home gia đình — Tổng quan hệ thống

Hệ thống này dùng để theo dõi và điều khiển các thiết bị trong **một gia đình**
(khoảng mười tài khoản). Đây không phải mô hình nhiều hộ gia đình: mọi tài
khoản hợp lệ cùng xem được trạng thái nhà và điều khiển quạt/đèn.

## 1. Thành phần và đường đi dữ liệu

```text
ESP32 --MQTT/TCP--> Pi Mosquitto --MQTTS bridge--> VPS Mosquitto <--> FastAPI
STM32 --Modbus RTU--> Pi gateway --MQTT---------> Pi Mosquitto
Frontend --REST/WebSocket-------------------------------> FastAPI
```

- `Device_Esp32/`, `Device_Stm32/`: firmware của thiết bị.
- `gateway-pi/`: gateway Modbus RTU cho STM32 và cấu hình Mosquitto local/bridge.
- `node-red/`: các luật tự động hiện có, ví dụ bật/tắt quạt theo nhiệt độ.
- `backend-fastapi/`: đăng nhập, API, database, MQTT broker và WebSocket.
- `frontend/`: dashboard trình duyệt.

ESP32 kết nối trực tiếp tới Mosquitto nội bộ trên Pi; không đi qua tiến trình
gateway Modbus. Pi bridge các topic local lên VPS. Topic ESP32 có dạng
`home/v1/<USER_ID>/<ROOM_ID>/<DEVICE_ID>/...`; `USER_ID` cũng là MQTT username.
Hướng dẫn cấu hình, topic và kiểm tra MQTT nằm trong
[Raspberry Pi gateway README](gateway-pi/README.md).

Khi người dùng bấm bật quạt/đèn, lệnh đi theo đường:

```text
Frontend -> FastAPI -> VPS Mosquitto -> Pi bridge/Node-RED
                                      |-> STM32: gateway ghi rồi đọc lại holding register
                                      `-> ESP32: MQTT command -> GPIO -> MQTT state ACK
```

Lệnh HTTP trả `202 Accepted` chỉ nói rằng backend đã nhận và publish MQTT.
Dashboard chỉ coi lệnh đã hoàn tất khi nhận đúng `command_id`: nhánh STM32 được
gateway xác nhận sau khi đọc lại holding register; nhánh ESP32 phát state ACK
`confirmed/failed` sau khi xử lý GPIO hoặc chế độ đèn.

## 2. Vai trò tài khoản

| Chức năng | Thành viên (`user`) | Quản trị (`admin`) |
| --- | :---: | :---: |
| Đăng nhập, xem realtime và trạng thái thiết bị | Có | Có |
| Bật/tắt quạt và đèn | Có | Có |
| Nhận telemetry/trạng thái qua WebSocket | Có | Có |
| Nhận và xem cảnh báo | Không | Có |
| Xem lịch sử cảm biến | Có | Có |
| Tạo và quản lý tài khoản thường | Không | Có |
| Thay đổi luật tự động/ngưỡng | Chưa có API | Chỉ admin khi được bổ sung |
| Xem trạng thái/audit lệnh điều khiển | Có | Có |

Các API thiết bị, telemetry, lịch sử và điều khiển dành cho mọi tài khoản đã
đăng nhập. Danh sách cảnh báo, xác nhận cảnh báo và quản lý user yêu cầu `admin`.

## 3. Quy tắc email và mật khẩu

Email là định danh **phân biệt chính xác chữ hoa/thường** trong cấu hình này.
Admin cần tạo đúng email mong muốn; người dùng phải nhập lại đúng chuỗi đó khi
đăng nhập. Ví dụ `Lan@example.com` và `lan@example.com` là hai định danh khác
nhau. Không có tự động `trim()` hoặc `lower()` khi login.

Mật khẩu phải dài 8–128 ký tự, có chữ hoa, chữ thường và chữ số. Mật khẩu luôn
được băm ở backend, không lưu dạng văn bản thuần. Không đưa token,
mật khẩu MQTT hoặc private key vào Git, README, frontend hay log.

## 4. API chính

| API | Quyền | Mục đích |
| --- | --- | --- |
| `POST /api/v1/auth/login` | Public | Đăng nhập, nhận access/refresh token |
| `POST /api/v1/auth/change-password` | User/Admin | Đổi mật khẩu của chính mình, trả token mới |
| `GET /api/v1/devices` | User/Admin | Danh sách và trạng thái thiết bị |
| `GET /api/v1/sensors/latest` | User/Admin | Số đo gần nhất |
| `GET /api/v1/sensors/history` | User/Admin | Lịch sử raw hoặc bucket `1m/5m/1h/1d` |
| `GET /api/v1/alerts` | Admin | Cảnh báo hiện có |
| `POST /api/v1/devices/{device_id}/control` | User/Admin | Điều khiển `fan` hoặc `light` |
| `GET /api/v1/commands` | User/Admin | Audit và trạng thái lệnh điều khiển |
| `WS /ws/telemetry` | User/Admin | Telemetry, command status và online/offline; alert chỉ gửi admin |
| `GET/POST /api/v1/users` | Admin | Quản lý tài khoản |
| `PATCH /api/v1/users/{id}` | Admin | Đổi email/mật khẩu hoặc khóa/mở tài khoản thường |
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

### Admin cập nhật tài khoản thường

```http
PATCH /api/v1/users/7
Content-Type: application/json

{ "is_active": false }
```

Có thể gửi `email`, `password` và/hoặc `is_active`. Hệ thống chỉ có một admin;
endpoint này không cho đổi role hay sửa/xóa tài khoản admin. Khi mật khẩu hoặc
trạng thái hoạt động thay đổi, token cũ của user đó bị vô hiệu hóa.

### Admin xác nhận cảnh báo

```http
POST /api/v1/alerts/42/acknowledge
```

Lệnh này chỉ đánh dấu cảnh báo `42` là đã được đọc (`acknowledged: true`). Nó
không tắt thiết bị, không xóa cảnh báo và không coi sự cố đã được xử lý.

> Lưu ý khi cập nhật: token cũ chưa có `token_version` sẽ không còn hợp lệ.
> Mọi người chỉ cần đăng nhập lại một lần sau khi backend mới được triển khai.

## 6. Việc nên làm tiếp

1. Bổ sung integration test với broker MQTT và phần cứng thật cho cả hai nhánh
   ACK ESP32 và Modbus, bao gồm mất kết nối, gửi trùng và timeout.
2. Thêm API quản lý automation rule cho admin, sau đó chuyển các ngưỡng cố định
   trong Node-RED sang cấu hình có kiểm tra dữ liệu đầu vào.
3. Bổ sung integration/load test với PostgreSQL, Mosquitto và phần cứng thật.
4. Hoàn thiện metrics, backup/restore và runbook xử lý sự cố production.

## 7. Chạy nhanh

Xem hướng dẫn chi tiết theo từng thành phần:

- [Backend FastAPI](backend-fastapi/README.md)
- [Frontend dashboard](frontend/README.md)
- [Raspberry Pi gateway](gateway-pi/README.md)
- [Vận hành, backup và rollback](OPERATIONS.md)

Frontend:

```powershell
cd frontend
npm.cmd install
npm.cmd run dev
```

Backend cần cấu hình `backend-fastapi/.env` trước khi chạy Docker Compose. Không
chia sẻ file `.env` hoặc các private key trong thư mục `certs/`.
