# Hướng dẫn tạo .venv cho từng service

Dự án này dùng **môi trường ảo riêng (.venv)** cho mỗi service Python.  
Không dùng chung 1 `.venv` ở thư mục gốc để tránh xung đột thư viện (ví dụ `RPi.GPIO` chỉ cài được trên Raspberry Pi).

## 1. Xóa .venv cũ ở thư mục gốc (nếu có)

```powershell
# Chạy ở thư mục gốc: C:\Users\User\Desktop\NEWW
Remove-Item -Recurse -Force .venv
```

## 2. Tạo .venv cho backend-fastapi

```powershell
cd C:\Users\User\Desktop\NEWW\backend-fastapi
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install --upgrade pip
pip install -r requirements.txt
```

## 3. Tạo .venv cho gateway-pi (chỉ trên Raspberry Pi)

> ⚠️ `gateway-pi` chứa `RPi.GPIO`, không thể cài trên Windows. Hãy thực hiện bước này trực tiếp trên Raspberry Pi.

```bash
cd ~/Desktop/NEWW/gateway-pi
python3 -m venv .venv
source .venv/bin/activate
pip install --upgrade pip
pip install -r requirements.txt
```

## 4. Chạy code (mỗi lần mở terminal mới)

```powershell
# Ví dụ chạy backend-fastapi
cd C:\Users\User\Desktop\NEWW\backend-fastapi
.venv\Scripts\Activate.ps1
python main.py
```

## 5. Lưu ý khi làm việc với Git

- Thư mục `.venv/` **không được commit** lên Git (đã có trong `.gitignore`).
- Khi chia sẻ dự án, người khác chỉ cần clone code rồi tự chạy các bước ở trên để tạo `.venv` và cài thư viện.