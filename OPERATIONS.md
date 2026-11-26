# Production operations

## Health checks

- `GET /health/live`: kiểm tra process FastAPI.
- `GET /health/ready`: chỉ trả thành công khi PostgreSQL và MQTT sẵn sàng.
- Theo dõi thêm số bản ghi `device_commands` ở trạng thái `timed_out`, kích
  thước SQLite outbox và thời gian `devices.last_seen_at`.

## PostgreSQL backup

Chạy trên VPS và lưu file ngoài Docker volume:

```bash
mkdir -p ./backups
docker exec smarthome-db pg_dump \
  --username "$POSTGRES_USER" \
  --dbname "$POSTGRES_DB" \
  --format=custom > "./backups/smarthome-$(date +%Y%m%d-%H%M%S).dump"
```

Không commit file backup. Mã hóa và sao chép backup sang một vị trí khác VPS.
Định kỳ thử restore trên database tạm; backup chưa từng restore thử không được
coi là backup đáng tin cậy.

## Restore drill

```bash
createdb smarthome_restore_test
pg_restore --clean --if-exists --no-owner \
  --dbname smarthome_restore_test ./backups/<backup-file>.dump
```

Không chạy `--clean` vào production database khi chưa có maintenance window và
backup đã được xác minh.

## Gateway outbox

`GATEWAY_OUTBOX_PATH` phải nằm trên filesystem bền vững. Dừng gateway trước khi
sao chép file SQLite và các file `-wal`/`-shm`. Không xóa outbox để xử lý backlog;
gateway sẽ gửi lại theo FIFO khi broker phục hồi.

## Deployment/rollback

1. Backup database và ghi lại image tag đang chạy.
2. Build image với tag bất biến, không dùng `latest`.
3. Chạy `alembic upgrade head` trước khi nhận traffic.
4. Kiểm tra `/health/ready`, đăng nhập, telemetry và một lệnh điều khiển thử.
5. Nếu application lỗi, rollback image. Chỉ downgrade database khi migration có
   downgrade an toàn và đã được thử trên bản restore.
