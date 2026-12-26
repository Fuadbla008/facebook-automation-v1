"""
database.py
-----------
SQLite for numbers queue.

New methods:
  - get_by_status(status)        -> filter by status
  - reset_to_pending(ids)        -> selected numbers → pending
  - reset_all_to_pending()       -> everything → pending
  - import_from_txt(path)        -> bulk import from txt file
  - export_by_status(status, p)  -> CSV export by filter
"""
import os
import sqlite3
from datetime import datetime

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DB_PATH = os.path.join(ROOT, "data.db")


class Database:
    def __init__(self, path: str = DB_PATH):
        self.path = path
        self._init_db()

    # ---------- helpers ----------
    def _connect(self):
        conn = sqlite3.connect(self.path, timeout=10.0)
        conn.execute("PRAGMA journal_mode=WAL")
        return conn

    def _init_db(self):
        with self._connect() as conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS numbers (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    number TEXT NOT NULL UNIQUE,
                    status TEXT DEFAULT 'pending',
                    error TEXT,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
            """)
            conn.execute("""
                CREATE TABLE IF NOT EXISTS otp_numbers (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    api_id TEXT UNIQUE,
                    msisdn TEXT,
                    country TEXT,
                    operator TEXT,
                    range_tag TEXT,
                    status TEXT DEFAULT 'allocated',
                    otp_code TEXT,
                    error TEXT,
                    allocated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
            """)

    # ---------- add ----------
    def add_numbers(self, numbers: list[str]) -> tuple[int, int]:
        added, skipped = 0, 0
        with self._connect() as conn:
            for num in numbers:
                try:
                    conn.execute(
                        "INSERT INTO numbers (number) VALUES (?)", (num,))
                    added += 1
                except sqlite3.IntegrityError:
                    skipped += 1
        return added, skipped

    # ---------- claim (atomic) ----------
    def claim_next(self):
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            cur = conn.execute(
                "SELECT id, number FROM numbers "
                "WHERE status='pending' ORDER BY id LIMIT 1")
            row = cur.fetchone()
            if row:
                conn.execute(
                    "UPDATE numbers SET status='processing', "
                    "updated_at=CURRENT_TIMESTAMP WHERE id=?", (row[0],))
            conn.commit()
            return row

    # ---------- status ----------
    def update_status(self, num_id: int, status: str, error: str | None = None):
        with self._connect() as conn:
            conn.execute(
                "UPDATE numbers SET status=?, error=?, "
                "updated_at=CURRENT_TIMESTAMP WHERE id=?",
                (status, error, num_id))

    def reset_processing(self):
        with self._connect() as conn:
            conn.execute(
                "UPDATE numbers SET status='pending' WHERE status='processing'")

    def reset_errors_to_pending(self):
        with self._connect() as conn:
            conn.execute(
                "UPDATE numbers SET status='pending', error=NULL "
                "WHERE status='error'")

    # ---------- NEW: reset selected ----------
    def reset_to_pending(self, ids: list[int]) -> int:
        """Selected IDs → pending. Returns count updated."""
        if not ids:
            return 0
        placeholders = ",".join("?" * len(ids))
        with self._connect() as conn:
            cur = conn.execute(
                f"UPDATE numbers SET status='pending', error=NULL, "
                f"updated_at=CURRENT_TIMESTAMP "
                f"WHERE id IN ({placeholders})",
                ids)
            return cur.rowcount

    def reset_all_to_pending(self):
        with self._connect() as conn:
            conn.execute(
                "UPDATE numbers SET status='pending', error=NULL")

    # ---------- NEW: filter query ----------
    def get_by_status(self, status: str | None = None):
        """status=None or 'all' → all rows. Otherwise filter."""
        with self._connect() as conn:
            if not status or status == "all":
                cur = conn.execute(
                    "SELECT id, number, status, error, updated_at "
                    "FROM numbers ORDER BY id")
            else:
                cur = conn.execute(
                    "SELECT id, number, status, error, updated_at "
                    "FROM numbers WHERE status=? ORDER BY id",
                    (status,))
            return cur.fetchall()

    def get_all(self):
        return self.get_by_status(None)

    def get_counts(self) -> dict:
        with self._connect() as conn:
            cur = conn.execute(
                "SELECT status, COUNT(*) FROM numbers GROUP BY status")
            return dict(cur.fetchall())

    # ---------- modify ----------
    def remove_number(self, num_id: int):
        with self._connect() as conn:
            conn.execute("DELETE FROM numbers WHERE id=?", (num_id,))

    def clear_all(self):
        with self._connect() as conn:
            conn.execute("DELETE FROM numbers")

    # ---------- NEW: import / export ----------
    def import_from_txt(self, path: str) -> tuple[int, int]:
        """Read one number per line from txt, dedupe via add_numbers."""
        with open(path, "r", encoding="utf-8") as f:
            lines = [l.strip() for l in f if l.strip()]
        return self.add_numbers(lines)

    def export_by_status(self, status: str, path: str) -> int:
        """Export filtered rows as CSV. Returns row count."""
        rows = self.get_by_status(status)
        with open(path, "w", encoding="utf-8") as f:
            f.write("id,number,status,error,updated_at\n")
            for row in rows:
                f.write(",".join(
                    str(x) if x is not None else "" for x in row) + "\n")
        return len(rows)

    def export_to_file(self, path: str):
        return self.export_by_status("all", path)
    
    # ============ OTP ACCOUNT (new table) ============
    def otp_add(self, api_id: str, msisdn: str, country: str,
                operator: str, range_tag: str) -> bool:
        """Insert a new allocated OTP number. Returns False if duplicate."""
        with self._connect() as conn:
            try:
                conn.execute(
                    "INSERT INTO otp_numbers "
                    "(api_id, msisdn, country, operator, range_tag) "
                    "VALUES (?, ?, ?, ?, ?)",
                    (api_id, msisdn, country, operator, range_tag))
                return True
            except sqlite3.IntegrityError:
                return False

    def otp_update_status(self, api_id: str, status: str,
                          otp_code: str | None = None,
                          error: str | None = None):
        with self._connect() as conn:
            conn.execute(
                "UPDATE otp_numbers SET status=?, otp_code=?, error=?, "
                "updated_at=CURRENT_TIMESTAMP WHERE api_id=?",
                (status, otp_code, error, api_id))

    def otp_get_active_count(self) -> int:
        with self._connect() as conn:
            cur = conn.execute(
                "SELECT COUNT(*) FROM otp_numbers "
                "WHERE status IN ('allocated', 'processing')")
            return cur.fetchone()[0]

    def otp_get_all(self):
        with self._connect() as conn:
            cur = conn.execute(
                "SELECT id, api_id, msisdn, country, operator, range_tag, "
                "status, otp_code, error, allocated_at, updated_at "
                "FROM otp_numbers ORDER BY id DESC")
            return cur.fetchall()

    def otp_get_counts(self) -> dict:
        with self._connect() as conn:
            cur = conn.execute(
                "SELECT status, COUNT(*) FROM otp_numbers GROUP BY status")
            return dict(cur.fetchall())

    def otp_remove(self, api_id: str):
        with self._connect() as conn:
            conn.execute("DELETE FROM otp_numbers WHERE api_id=?", (api_id,))

    def otp_clear_all(self):
        with self._connect() as conn:
            conn.execute("DELETE FROM otp_numbers")

    def otp_export(self, path: str):
        rows = self.otp_get_all()
        with open(path, "w", encoding="utf-8") as f:
            f.write("id,api_id,msisdn,country,operator,range,status,otp,error,allocated,updated\n")
            for row in rows:
                f.write(",".join(
                    str(x) if x is not None else "" for x in row) + "\n")