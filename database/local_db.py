import sqlite3
import json
import threading
from pathlib import Path


class LocalDB:
    def __init__(self, db_path="local_data.db"):
        self.db_path = Path(db_path)
        # Allow connections from background threads
        self.conn = sqlite3.connect(self.db_path, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        # Use a reentrant lock because some methods call others that also
        # acquire the lock (e.g. upsert_remote_item -> update_item).
        self._lock = threading.RLock()
        self._ensure_schema()

    def _ensure_schema(self):
        """Initialize or update schema, adding missing columns if needed."""
        schema_file = Path(__file__).parent / "schema.sql"
        with self._lock:
            with open(schema_file, "r") as f:
                sql = f.read()
            self.conn.executescript(sql)
            
            # Check for environment_id column
            try:
                self.conn.execute("SELECT environment_id FROM items LIMIT 1")
            except sqlite3.OperationalError:
                print("[local_db] Adding environment_id column")
                self.conn.execute("ALTER TABLE items ADD COLUMN environment_id TEXT DEFAULT 'shared'")
            
            self.conn.commit()

    def get_items(self, user_id):
        """Get items visible to user (owned or shared)."""
        with self._lock:
            cur = self.conn.cursor()
            try:
                # Try with environment_id column
                cur.execute("""
                    SELECT local_id, remote_id, user_id, name, description, 
                           quantity, location, environment_id, is_synced
                    FROM items 
                    WHERE user_id = ? OR environment_id = 'shared'
                """, (user_id,))
            except sqlite3.OperationalError as e:
                if "no such column: environment_id" in str(e):
                    # Fallback if column doesn't exist
                    print("[local_db] environment_id missing, using basic query")
                    cur.execute("""
                        SELECT local_id, remote_id, user_id, name, description,
                               quantity, location, is_synced
                        FROM items 
                        WHERE user_id = ?
                    """, (user_id,))
                    rows = cur.fetchall()
                    # Add environment_id to results
                    return [{**dict(row), "environment_id": "shared"} for row in rows]
                raise
            return [dict(row) for row in cur.fetchall()]

    def insert_item(self, user_id, name, desc, qty, loc):
        with self._lock:
            cur = self.conn.cursor()
            # Check if environment_id exists
            try:
                cur.execute("SELECT environment_id FROM items LIMIT 1")
                has_env_id = True
            except sqlite3.OperationalError:
                has_env_id = False
                # Add the column
                cur.execute("ALTER TABLE items ADD COLUMN environment_id TEXT DEFAULT 'shared'")
                self.conn.commit()
            
            if has_env_id:
                cur.execute("""
                    INSERT INTO items (user_id, name, description, quantity, location, environment_id, is_synced)
                    VALUES (?, ?, ?, ?, ?, ?, 0)
                """, (user_id, name, desc, qty, loc, 'shared'))
            else:
                cur.execute("""
                    INSERT INTO items (user_id, name, description, quantity, location, is_synced)
                    VALUES (?, ?, ?, ?, ?, 0)
                """, (user_id, name, desc, qty, loc))
            
            self.conn.commit()
            return cur.lastrowid

    def update_item(self, local_id, **updates):
        with self._lock:
            # Remove environment_id if column doesn't exist
            try:
                self.conn.execute("SELECT environment_id FROM items LIMIT 1")
            except sqlite3.OperationalError:
                updates.pop("environment_id", None)
            
            fields = ", ".join([f"{k} = ?" for k in updates])
            values = list(updates.values()) + [local_id]
            self.conn.execute(f"UPDATE items SET {fields}, is_synced = 0, last_modified = datetime('now') WHERE local_id = ?", values)
            self.conn.commit()

    def upsert_remote_item(self, remote_item):
        """Insert or update an item from Supabase."""
        with self._lock:
            remote_id = remote_item.get("id")
            if not remote_id:
                return False
                
            # Check if we already have this item
            cur = self.conn.cursor()
            cur.execute("SELECT local_id FROM items WHERE remote_id = ?", (remote_id,))
            row = cur.fetchone()
            
            if row:
                # Update existing item
                local_id = row[0]
                # Remove id/remote_id from updates
                updates = {k: v for k, v in remote_item.items() 
                         if k not in ("id", "remote_id")}
                self.update_item(local_id, **updates)
                return local_id
            else:
                # Insert new item
                cur.execute("""
                    INSERT INTO items (remote_id, user_id, name, description, quantity, location, is_synced)
                    VALUES (?, ?, ?, ?, ?, ?, 1)
                """, (
                    remote_id,
                    remote_item.get("user_id"),
                    remote_item.get("name"),
                    remote_item.get("description"),
                    remote_item.get("quantity", 0),
                    remote_item.get("location"),
                ))
                self.conn.commit()
                return cur.lastrowid

    def get_item_by_remote_id(self, remote_id):
        with self._lock:
            cur = self.conn.cursor()
            cur.execute("SELECT * FROM items WHERE remote_id = ?", (remote_id,))
            row = cur.fetchone()
            return dict(row) if row else None

    def get_item_by_local_id(self, local_id):
        with self._lock:
            cur = self.conn.cursor()
            cur.execute("SELECT * FROM items WHERE local_id = ?", (local_id,))
            row = cur.fetchone()
            return dict(row) if row else None

    def set_remote_id_and_synced(self, local_id, remote_id):
        with self._lock:
            self.conn.execute("UPDATE items SET remote_id = ?, is_synced = 1 WHERE local_id = ?", (remote_id, local_id))
            self.conn.commit()

    def delete_item(self, local_id):
        with self._lock:
            self.conn.execute("DELETE FROM items WHERE local_id = ?", (local_id,))
            self.conn.commit()

    def mark_synced(self, local_id):
        with self._lock:
            self.conn.execute("UPDATE items SET is_synced = 1 WHERE local_id = ?", (local_id,))
            self.conn.commit()

    def get_unsynced_changes(self):
        with self._lock:
            cur = self.conn.cursor()
            cur.execute("SELECT * FROM change_log ORDER BY timestamp ASC")
            return [dict(row) for row in cur.fetchall()]

    def clear_synced_changes(self, ids):
        """Remove change_log rows with the given ids."""
        if not ids:
            return
        placeholders = ",".join(["?"] * len(ids))
        with self._lock:
            self.conn.execute(f"DELETE FROM change_log WHERE id IN ({placeholders})", tuple(ids))
            self.conn.commit()

    def log_change(self, table, record_id, operation, data):
        with self._lock:
            data_json = json.dumps(data) if data else None
            self.conn.execute("""
                INSERT INTO change_log (table_name, record_local_id, operation, data_snapshot)
                VALUES (?, ?, ?, ?)
            """, (table, record_id, operation, data_json))
            self.conn.commit()

    def clear_change(self, change_id):
        with self._lock:
            self.conn.execute("DELETE FROM change_log WHERE id = ?", (change_id,))
            self.conn.commit()

    def get_last_sync_time(self, table_name):
        with self._lock:
            cur = self.conn.cursor()
            cur.execute("SELECT last_sync_time FROM sync_state WHERE table_name = ?", (table_name,))
            row = cur.fetchone()
            return row[0] if row and row[0] else None

    def update_sync_time(self, table_name, last_sync_time):
        with self._lock:
            cur = self.conn.cursor()
            cur.execute("REPLACE INTO sync_state (table_name, last_sync_time) VALUES (?, ?)", (table_name, last_sync_time))
            self.conn.commit()