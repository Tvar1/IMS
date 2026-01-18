import sqlite3
import json
import threading
from pathlib import Path


class LocalDB:
    def __init__(self, db_path="local_data.db"):
        self.db_path = Path(db_path)
        # Allow connections from background threads (we use a single connection across threads)
        # Note: setting check_same_thread=False requires care; LocalDB serializes access via the sqlite connection.
        self.conn = sqlite3.connect(self.db_path, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        # simple lock to serialize access from multiple threads
        self._lock = threading.Lock()
        self.init_schema()

    def init_schema(self):
        schema_file = Path(__file__).parent / "schema.sql"
        with self._lock:
            with open(schema_file, "r") as f:
                sql = f.read()
            self.conn.executescript(sql)
            self.conn.commit()

    # ---------- ITEM OPERATIONS ----------
    def insert_item(self, user_id, name, desc, qty, loc):
        with self._lock:
            cur = self.conn.cursor()
            cur.execute("""
                INSERT INTO items (user_id, name, description, quantity, location, environment_id, is_synced)
                VALUES (?, ?, ?, ?, ?, ?, 0)
            """, (user_id, name, desc, qty, loc, 'shared'))
            self.conn.commit()
            return cur.lastrowid

    def get_items(self, user_id):
        with self._lock:
            cur = self.conn.cursor()
            # Return items owned by user OR items in the shared environment
            cur.execute("SELECT * FROM items WHERE user_id = ? OR environment_id = 'shared'", (user_id,))
            return [dict(row) for row in cur.fetchall()]

    def update_item(self, local_id, **updates):
        with self._lock:
            fields = ", ".join([f"{k} = ?" for k in updates])
            values = list(updates.values()) + [local_id]
            self.conn.execute(f"UPDATE items SET {fields}, is_synced = 0, last_modified = datetime('now') WHERE local_id = ?", values)
            self.conn.commit()

    def delete_item(self, local_id):
        with self._lock:
            self.conn.execute("DELETE FROM items WHERE local_id = ?", (local_id,))
            self.conn.commit()

    # ---------- CHANGE LOG ----------
    def log_change(self, table_name, record_local_id, operation, data=None):
        with self._lock:
            self.conn.execute("""
                INSERT INTO change_log (table_name, record_local_id, operation, data_snapshot)
                VALUES (?, ?, ?, ?)
            """, (table_name, record_local_id, operation, json.dumps(data) if data else None))
            self.conn.commit()

    def get_unsynced_changes(self):
        with self._lock:
            cur = self.conn.cursor()
            cur.execute("SELECT * FROM change_log ORDER BY timestamp ASC")
            return [dict(row) for row in cur.fetchall()]

    def clear_synced_changes(self, record_ids):
        if not record_ids:
            return
        with self._lock:
            placeholders = ",".join(["?"] * len(record_ids))
            self.conn.execute(f"DELETE FROM change_log WHERE id IN ({placeholders})", record_ids)
            self.conn.commit()

    # ---------- SYNC METADATA ----------
    def get_last_sync_time(self, table_name):
        with self._lock:
            cur = self.conn.cursor()
            cur.execute("SELECT last_sync_time FROM sync_state WHERE table_name = ?", (table_name,))
            row = cur.fetchone()
            return row["last_sync_time"] if row else None

    def update_sync_time(self, table_name, timestamp):
        with self._lock:
            self.conn.execute("""
                INSERT INTO sync_state (table_name, last_sync_time)
                VALUES (?, ?)
                ON CONFLICT(table_name) DO UPDATE SET last_sync_time = excluded.last_sync_time
            """, (table_name, timestamp))
            self.conn.commit()

    # ---------- SESSION ----------
    def save_session(self, user_id, access_token, refresh_token, expires_at=None):
        with self._lock:
            self.conn.execute("""
                INSERT INTO user_session (user_id, access_token, refresh_token, expires_at)
                VALUES (?, ?, ?, ?)
            """, (user_id, access_token, refresh_token, expires_at))
            self.conn.commit()

    def get_session(self):
        with self._lock:
            cur = self.conn.cursor()
            cur.execute("SELECT * FROM user_session ORDER BY id DESC LIMIT 1")
            row = cur.fetchone()
            return dict(row) if row else None

    # ---------- HELPERS FOR SYNC ----------
    def get_item_by_local_id(self, local_id):
        with self._lock:
            cur = self.conn.cursor()
            cur.execute("SELECT * FROM items WHERE local_id = ?", (local_id,))
            row = cur.fetchone()
            return dict(row) if row else None

    def get_item_by_remote_id(self, remote_id):
        with self._lock:
            cur = self.conn.cursor()
            cur.execute("SELECT * FROM items WHERE remote_id = ?", (remote_id,))
            row = cur.fetchone()
            return dict(row) if row else None

    def set_remote_id_and_synced(self, local_id, remote_id):
        with self._lock:
            self.conn.execute("UPDATE items SET remote_id = ?, is_synced = 1 WHERE local_id = ?", (remote_id, local_id))
            self.conn.commit()

    def mark_synced(self, local_id):
        with self._lock:
            self.conn.execute("UPDATE items SET is_synced = 1 WHERE local_id = ?", (local_id,))
            self.conn.commit()

    def upsert_remote_item(self, remote_row):
        # Insert or update a remote-originated row into local DB and mark it synced
        with self._lock:
            existing = self.get_item_by_remote_id(remote_row.get("id"))
            if existing:
                # Update allowed columns
                self.conn.execute(
                    "UPDATE items SET user_id = ?, name = ?, description = ?, quantity = ?, location = ?, environment_id = ?, last_modified = datetime('now'), is_synced = 1 WHERE remote_id = ?",
                    (remote_row.get("user_id"), remote_row.get("name"), remote_row.get("description"), remote_row.get("quantity"), remote_row.get("location"), remote_row.get("environment_id"), remote_row.get("id"))
                )
                self.conn.commit()
                return existing["local_id"]
            else:
                cur = self.conn.cursor()
                cur.execute(
                    """
                    INSERT INTO items (remote_id, user_id, name, description, quantity, location, environment_id, is_synced)
                    VALUES (?, ?, ?, ?, ?, ?, ?, 1)
                    """,
                    (remote_row.get("id"), remote_row.get("user_id"), remote_row.get("name"), remote_row.get("description"), remote_row.get("quantity"), remote_row.get("location"), remote_row.get("environment_id"))
                )
                self.conn.commit()
                return cur.lastrowid
