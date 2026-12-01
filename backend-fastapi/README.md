# Backend FastAPI

Backend của Smart Home IoT Platform, sử dụng FastAPI, SQLAlchemy 2, Alembic,
PostgreSQL/TimescaleDB, Mosquitto và WebSocket.

## Cấu trúc

```text
app/
├── api/v1/       # REST auth, users, devices, commands, sensors, alerts
├── api/websocket.py
├── core/         # settings, database, JWT/Argon2
├── models/       # SQLAlchemy entities
├── mqtt/         # MQTT ingest, command publish, WebSocket fan-out
├── schemas/      # Pydantic request/response và MQTT validation
└── main.py       # lifespan, offline/command monitor, health endpoints
alembic/          # nguồn duy nhất quản lý database schema
tests/            # unit tests validation và contracts
```

## Chạy local

```powershell
python -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
Copy-Item .env.example .env
# Thay toàn bộ password/secret/domain mẫu trong .env trước khi chạy.
.venv\Scripts\alembic.exe upgrade head
.venv\Scripts\uvicorn.exe app.main:app --host 127.0.0.1 --port 8000 --reload
```

OpenAPI: `http://127.0.0.1:8000/docs`.

Alembic là nguồn duy nhất được phép thay đổi schema. Ứng dụng không gọi
`create_all()` hoặc tự chạy DDL khi startup.

Bootstrap admin chỉ tạo tài khoản nếu email cấu hình chưa tồn tại. Để thay
admin hiện tại, đặt `BOOTSTRAP_ADMIN_EMAIL` và mật khẩu đủ chính sách, rồi bật
`BOOTSTRAP_ADMIN_REPLACE_EXISTING=true` cho lần khởi động có chủ đích. Trong
cùng transaction, admin cũ sẽ bị hạ role, vô hiệu hóa và thu hồi refresh token.
Sau khi xác nhận đăng nhập được bằng tài khoản mới, tắt cờ này.

## Chạy bằng Docker Compose

```powershell
Copy-Item .env.example .env
# Điền secret/domain thật trong .env.
docker compose up -d --build
```

Compose chạy TimescaleDB, backend, Mosquitto, frontend và Traefik. Database chỉ
bind vào loopback để truy cập qua SSH tunnel; HTTP và MQTTS được Traefik cấp TLS.

## API chính

| Method | Endpoint | Quyền | Mục đích |
| --- | --- | --- | --- |
| POST | `/api/v1/auth/login` | Public | Access/refresh token |
| POST | `/api/v1/auth/refresh` | Public | Atomic one-time token rotation |
| POST | `/api/v1/auth/change-password` | User/Admin | Đổi mật khẩu và revoke session cũ |
| GET/POST | `/api/v1/users` | Admin | Quản lý tài khoản thường |
| GET | `/api/v1/devices` | User/Admin | Thiết bị và trạng thái phần cứng |
| POST | `/api/v1/devices/{id}/control` | User/Admin | Tạo lệnh có `command_id` |
| GET | `/api/v1/commands` | User/Admin | Audit `accepted/confirmed/failed/timed_out` |
| GET | `/api/v1/sensors/history` | User/Admin | Raw hoặc Timescale time bucket |
| GET/POST | `/api/v1/alerts` | Admin | Xem/xác nhận cảnh báo |
| WS | `/ws/telemetry` | User/Admin | Realtime telemetry và trạng thái |

Lệnh điều khiển trả `202 Accepted`; đây chưa phải xác nhận phần cứng. Với STM32,
gateway đọc lại Modbus holding register rồi gửi `confirmed/failed`. Với ESP32, firmware phát
ACK trên `home/v1/<user>/<room>/<device>/state/#` kèm đúng `command_id` sau khi
xử lý GPIO hoặc chế độ đèn. Backend đối chiếu thiết bị, target và `command_id`;
lệnh chưa có phản hồi sẽ thành `timed_out` sau `COMMAND_TIMEOUT_SECONDS`.

FastAPI nhận cả aggregate telemetry của Pi gateway và telemetry ESP32 theo
topic `home/v1/<user>/<room>/<device>/telemetry/<sensor_id>/<measurement>`.
`occupancy` được chuẩn hóa thành sensor type `motion` trước khi lưu.

## Health và kiểm thử

- `GET /health/live`: process đang chạy.
- `GET /health/ready`: PostgreSQL và MQTT sẵn sàng.

```powershell
.venv\Scripts\python.exe -m pytest tests -q
.venv\Scripts\python.exe -m ruff check app tests
```

## Bảo mật

- Không commit `.env`, password file hoặc private key.
- Password dùng Argon2 và phải có 8–128 ký tự, chữ hoa, chữ thường, chữ số.
- JWT secret tối thiểu 32 ký tự và không được dùng placeholder.
- Refresh token được lưu theo session, rotate nguyên tử và có thể revoke.
- Alert/user administration yêu cầu role `admin`.
- MQTT public bắt buộc đi qua MQTTS; broker nội bộ từ chối anonymous client.
