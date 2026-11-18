"""Kết nối Postgres và tạo bảng. Các tiến trình (API, relay, worker) cùng gọi migrate() lúc khởi động;
advisory lock bảo đảm chỉ một tiến trình chạy CREATE TABLE tại một thời điểm."""
import time
from pathlib import Path

import psycopg
from psycopg.rows import dict_row

SCHEMA = (Path(__file__).parent / "schema.sql").read_text(encoding="utf-8")
MIGRATE_LOCK = 4242


def connect(url, retries=30):
    """Kết nối, chờ Postgres sẵn sàng khi container vừa khởi động."""
    for i in range(retries):
        try:
            return psycopg.connect(url, row_factory=dict_row)
        except psycopg.OperationalError:
            if i == retries - 1:
                raise
            time.sleep(1)


def migrate(url):
    with connect(url) as conn:
        conn.execute("SELECT pg_advisory_lock(%s)", (MIGRATE_LOCK,))
        try:
            conn.execute(SCHEMA)
            conn.commit()
        finally:
            conn.execute("SELECT pg_advisory_unlock(%s)", (MIGRATE_LOCK,))
            conn.commit()
