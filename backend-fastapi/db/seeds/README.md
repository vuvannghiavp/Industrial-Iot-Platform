# Database Seeds

Thư mục chứa các file SQL seed dữ liệu tham chiếu (reference data).

## Quy tắc
- Mỗi file phải **idempotent**: chạy nhiều lần vẫn không bị lỗi (dùng `ON CONFLICT DO NOTHING` cho PostgreSQL).
- Chỉ seed dữ liệu hệ thống (roles, admin bootstrap, cấu hình mặc định).
- Không seed dữ liệu cảm biến thử nghiệm vào đây.

## Thứ tự chạy
Sau khi chạy `alembic upgrade head`, chạy các file seed theo thứ tự số:

```bash
psql -d smarthome -f db/seeds/01_roles_and_admin.sql
```

hoặc trong DBeaver: mở file SQL → Execute.