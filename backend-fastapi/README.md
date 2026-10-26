# Backend FastAPI — Enterprise Base

Smart Home IoT Platform backend service. Built with **FastAPI + SQLAlchemy 2.0 + Alembic + PostgreSQL/TimescaleDB**.

## Cấu trúc thư mục (Enterprise Layered)

```
backend-fastapi/
├── app/
│   ├── __init__.py
│   ├── main.py                 # FastAPI app factory, middleware, exception handlers
│   ├── api/
│   │   ├── __init__.py
│   │   ├── deps.py             # Dependencies: get_db, get_current_user
│   │   └── v1/
│   │       ├── __init__.py
│   │       ├── api.py          # Router aggregator
│   │       ├── auth.py         # Login / register
│   │       ├── users.py        # User profile
│   │       └── devices.py      # Device CRUD
│   ├── core/
│   │   ├── __init__.py
│   │   ├── config.py           # Pydantic settings (.env)
│   │   ├── database.py         # SQLAlchemy engine, session, Base
│   │   └── security.py         # JWT, Argon2 password hashing
│   ├── models/
│   │   ├── __init__.py
│   │   └── entities.py         # SQLAlchemy models (User, Device, SensorReading, Alert)
│   ├── schemas/
│   │   ├── __init__.py
│   │   ├── user.py             # Pydantic user schemas
│   │   ├── token.py            # Pydantic token schemas
│   │   └── device.py           # Pydantic device schemas
│   ├── mqtt/
│   │   └── ...                 # MQTT service (IoT gateway)
│   └── main.py
├── alembic.ini                 # Alembic configuration
├── alembic/
│   ├── env.py                  # Alembic env (connects to SQLAlchemy Base)
│   └── versions/
│       └── 0001_init_baseline.py
├── db/
│   └── seeds/
│       ├── 01_roles_and_admin.sql
│       └── README.md
├── Dockerfile                  # Multi-stage build
├── docker-compose.yml          # PostgreSQL + Backend
├── Makefile                    # Common dev commands
├── .env.example                # Copy to .env before running
├── .env                        # Local secrets (gitignored)
├── requirements.txt            # Python dependencies
└── README.md
```

## Quy trình phát triển (Enterprise Workflow)

### 1. Cài đặt môi trường
```powershell
# Tạo .venv và cài thư viện
make install

# Hoặc thủ công:
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

### 2. Cấu hình biến môi trường
```powershell
# Copy file mẫu
copy .env.example .env
# Sửa .env với các giá trị thực (JWT_SECRET, DATABASE_URL, ...)
```

### 3. Chạy PostgreSQL (Docker)
```powershell
docker-compose up -d db
```

### 4. Chạy migration (tạo bảng)
```powershell
make migrate
# Hoặc:
.venv\Scripts\alembic.exe upgrade head
```

### 5. Chạy seed dữ liệu (idempotent)
```powershell
# Mở DBeaver hoặc psql, chạy:
db\seeds\01_roles_and_admin.sql
```

### 6. Khởi động backend
```powershell
make run
# Hoặc:
.venv\Scripts\uvicorn.exe app.main:app --host 127.0.0.1 --port 8000 --reload
```

Truy cập API docs: `http://127.0.0.1:8000/docs`

## Thay đổi schema (Migration)

Khi sửa model trong `app/models/entities.py`:

```powershell
# 1. Tạo file migration mới
.venv\Scripts\alembic.exe revision --autogenerate -m "ten_mo_ta"

# 2. Áp dụng vào database
.venv\Scripts\alembic.exe upgrade head
```

Không bao giờ sửa database trực tiếp bằng DBeaver trên production — phải qua Alembic migration và Git.

## Các endpoint chính

| Method | Endpoint | Mô tả |
|--------|----------|-------|
| POST | `/api/v1/auth/login` | Đăng nhập, nhận JWT |
| POST | `/api/v1/auth/register` | Đăng ký user mới |
| GET | `/api/v1/users/me` | Xem profile user hiện tại |
| GET | `/api/v1/devices` | Danh sách thiết bị |
| POST | `/api/v1/devices` | Thêm thiết bị mới |
| GET | `/api/v1/devices/{id}` | Chi tiết thiết bị |
| GET | `/health` | Kiểm tra sức khỏe service |

## Lưu ý bảo mật

- `.env` chứa secrets, **không bao giờ commit** lên Git (đã có trong `.gitignore`).
- `JWT_SECRET` phải ít nhất 32 ký tự, thay đổi trước khi deploy production.
- Mật khẩu được hash bằng Argon2 (không lưu plain text).
- Tất cả thay đổi cấu trúc DB phải qua Alembic migration.
