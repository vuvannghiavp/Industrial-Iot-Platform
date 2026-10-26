-- Seed: roles và admin bootstrap (idempotent)
-- Chạy sau khi migration tạo xong bảng users

INSERT INTO users (email, password_hash, role, is_active, token_version)
VALUES (
    'admin@localhost',
    '$2b$12$K1r4XzY9wQ2vE5nB7mL3oP6qR8sT0uV1wX2yZ3aB4cD5eF6gH7iJ', -- placeholder argon2 hash
    'admin',
    true,
    0
)
ON CONFLICT (email) DO NOTHING;