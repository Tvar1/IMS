-- ---------- LOCAL DATABASE SCHEMA ----------

-- Local mirror of Supabase 'items' table
CREATE TABLE IF NOT EXISTS items (
    local_id INTEGER PRIMARY KEY AUTOINCREMENT,
    remote_id INTEGER,                        -- Matches Supabase 'id' after sync
    user_id TEXT NOT NULL,
    name TEXT NOT NULL,
    description TEXT,
    quantity INTEGER DEFAULT 0,
    location TEXT,
    last_modified TEXT DEFAULT (datetime('now')),
    is_synced INTEGER DEFAULT 0,              -- 0 = not synced, 1 = synced
    environment_id TEXT DEFAULT 'shared'      -- Allows item sharing across environments
);

-- Change log for tracking unsynced operations
CREATE TABLE IF NOT EXISTS change_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    table_name TEXT NOT NULL,
    record_local_id INTEGER,
    operation TEXT CHECK(operation IN ('insert', 'update', 'delete')),
    timestamp TEXT DEFAULT (datetime('now')),
    data_snapshot TEXT
);

-- Session info for offline login
CREATE TABLE IF NOT EXISTS user_session (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id TEXT,
    access_token TEXT,
    refresh_token TEXT,
    expires_at TEXT,
    last_login TEXT DEFAULT (datetime('now'))
);

-- Sync metadata (last sync timestamps)
CREATE TABLE IF NOT EXISTS sync_state (
    table_name TEXT PRIMARY KEY,
    last_sync_time TEXT
);
