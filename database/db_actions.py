from config.supabase_config import supabase
from database.local_db import LocalDB
from database.sync_manager import SyncManager
from utils.network import is_online
from pathlib import Path


DB_PATH = "local/local_cache.db"
SESSION_FILE = "auth_cache.json"

# Ensure local directory exists for sqlite file
db_parent = Path(DB_PATH).parent
db_parent.mkdir(parents=True, exist_ok=True)

# Initialize shared instances
local_db = LocalDB(DB_PATH)
_auth_manager = None


def set_auth_manager(manager):
    """Inject a shared AuthManager instance (e.g., from main.py)."""
    global _auth_manager
    _auth_manager = manager


def _get_auth_manager():
    """Return the injected AuthManager, creating a fallback if needed."""
    global _auth_manager
    if _auth_manager is None:
        from auth.auth_manager import AuthManager as _AuthManager
        _auth_manager = _AuthManager(SESSION_FILE)
    return _auth_manager


# ---------- AUTH ----------
def sign_in(email, password):
    """Delegate sign in to AuthManager"""
    return _get_auth_manager().sign_in(email, password)


def sign_up(email, password):
    """Delegate sign up to AuthManager"""
    return _get_auth_manager().sign_up(email, password)


def get_cached_session():
    """Delegate session retrieval to AuthManager"""
    return _get_auth_manager().get_current_session()


# ---------- ITEMS ----------
def add_item(user_id, name, desc, qty, loc, environment_id='shared'):
    """Add an item to the inventory. All items are shared by default."""
    data = {
        "user_id": user_id,
        "name": name,
        "description": desc,
        "quantity": qty,
        "location": loc
    }
    # Only include environment_id if the column exists in Supabase
    if environment_id and environment_id != 'shared':
        data["environment_id"] = environment_id

    if is_online():
        try:
            print(f"[db_actions] add_item: sending data to remote: {data}")
            res = supabase.table("items").insert(data).execute()
            print(f"[db_actions] add_item: remote response type={type(res)}")
        except Exception as e:
            import traceback
            print(f"[db_actions] add_item: remote insert raised: {e}")
            traceback.print_exc()
            # Fallback to local save
            local_id = local_db.insert_item(user_id, name, desc, qty, loc)
            local_db.log_change("items", local_id, "insert", data)
            return {"status": "offline", "message": "Remote insert failed, saved locally", "error": str(e), "local_id": local_id}

        # Persist remote row into local DB so offline cache includes newly-created items
        try:
            if getattr(res, "data", None):
                remote_row = res.data[0]
                print(f"[db_actions] add_item: remote_row keys={list(remote_row.keys()) if isinstance(remote_row, dict) else 'non-dict'}")
                # upsert into local DB and mark synced
                local_db.upsert_remote_item(remote_row)
        except Exception as e:
            import traceback
            print(f"[db_actions] add_item: failed to upsert remote row into local DB: {e}")
            traceback.print_exc()
        return res
    else:
        local_id = local_db.insert_item(user_id, name, desc, qty, loc)
        # Log change for sync
        local_db.log_change("items", local_id, "insert", data)
        return {"status": "offline", "message": "Item saved locally", "local_id": local_id}


def get_items(user_id, query=""):
    """Return items visible to the user.

    Visible items are either owned by the user or part of the shared environment.
    Returns locally cached items when offline, and syncs with remote when online.
    """
    q = (query or "").strip().lower()
    try:
        print(f"[db_actions] get_items called user_id={user_id} online={is_online()}")
    except Exception:
        print(f"[db_actions] get_items called user_id={user_id} online=UNKNOWN")
    
    # Always try to get local items first
    try:
        rows = local_db.get_items(user_id)
        print(f"[db_actions] local_db.get_items returned {len(rows)} rows")
    except Exception as e:
        import traceback
        print(f"[db_actions] local_db.get_items raised: {e}")
        traceback.print_exc()
        rows = []
    # Map local schema (local_id) to a shape similar to Supabase (id)
    mapped = []
    for r in rows:
        item = dict(r)
        # expose a canonical 'id' for UI use while keeping local_id in DB
        item["id"] = item.get("local_id")
        # Ensure environment_id has a default
        if "environment_id" not in item:
            item["environment_id"] = "shared"
        mapped.append(item)
    
    print(f"[db_actions] mapped has {len(mapped)} items after local mapping")
    # Apply search filter if needed
    if q:
        mapped = [it for it in mapped if q in (str(it.get("name", "")).lower() + " " + 
                                             str(it.get("description", "")).lower() + " " + 
                                             str(it.get("location", "")).lower())]

    # If online, sync with remote but don't let errors block local data
    if is_online():
        try:
            res = supabase.table("items").select("*").limit(1000).execute()
            print(f"[db_actions] remote fetch type={type(res)}")
            if getattr(res, "data", None):
                # Track IDs we've already seen locally to avoid duplicates
                seen_ids = {str(item.get("id", "")) for item in mapped}
                print(f"[db_actions] seen_ids={seen_ids}")
                for remote_item in res.data:
                    try:
                        print(f"[db_actions] processing remote_item type={type(remote_item)}")
                        # Skip if we already have this item locally
                        if str(remote_item.get("id", "")) in seen_ids:
                            print("[db_actions] skipping already-seen remote_item")
                            continue
                        # Check visibility (shared or owned)
                        env = remote_item.get("environment_id") or "shared"
                        owner = remote_item.get("user_id")
                        visible = (env == "shared") or (owner == user_id)
                        if visible:
                            if q:
                                # Apply search filter
                                text = " ".join([str(remote_item.get(k, "")).lower() 
                                               for k in ("name", "description", "location")])
                                if q not in text:
                                    continue
                            # Add to results and cache locally
                            mapped.append(remote_item)
                            print(f"[db_actions] appended remote_item id={remote_item.get('id')}")
                            try:
                                local_db.upsert_remote_item(remote_item)
                                print(f"[db_actions] upsert_remote_item succeeded for remote id={remote_item.get('id')}")
                            except Exception as e:
                                print(f"[db_actions] upsert_remote_item failed: {e}")
                                import traceback
                                traceback.print_exc()
                    except Exception as e:
                        print(f"[db_actions] Error processing remote item: {e}")
                        import traceback
                        traceback.print_exc()
                        continue
        except Exception as e:
            print(f"[db_actions] Error syncing with remote: {e}")
            import traceback
            traceback.print_exc()
            # Continue with local data only
        try:
            res = supabase.table("items").select("*").limit(1000).execute()
            data = res.data or []
        except Exception:
            data = []

        filtered = []
        for item in data:
            try:
                env = item.get("environment_id") or "shared"
                owner = item.get("user_id")
                visible = (env == "shared") or (owner == user_id)
                if not visible:
                    continue

                if q:
                    text = " ".join([str(item.get(k, "")).lower() for k in ("name", "description", "location")])
                    if q in text:
                        filtered.append(item)
                else:
                    filtered.append(item)
            except Exception:
                continue

        # Persist fetched remote rows into local DB for offline availability
        for remote_row in filtered:
            try:
                local_db.upsert_remote_item(remote_row)
                print(f"[db_actions] upsert_remote_item persisted filtered remote id={remote_row.get('id')}")
            except Exception as e:
                print(f"[db_actions] upsert_remote_item(filtered) failed: {e}")
                import traceback
                traceback.print_exc()

        # Debug logging: reveal data shape sent to UI
        try:
            print(f"[db_actions] Returning {len(filtered)} remote items")
            if filtered:
                first = filtered[0]
                print(f"[db_actions] first item type={type(first)} keys={list(first.keys()) if isinstance(first, dict) else 'non-dict'}")
        except Exception:
            pass

        print("[db_actions] get_items returning to caller")
        return filtered

    else:
        rows = local_db.get_items(user_id)
        # Map local schema (local_id) to a shape similar to Supabase (id)
        mapped = []
        for r in rows:
            item = dict(r)
            # expose a canonical 'id' for UI use while keeping local_id in DB
            item["id"] = item.get("local_id")
            mapped.append(item)
        # Apply client-side search when offline
        if q:
            mapped = [it for it in mapped if q in (str(it.get("name", "")).lower() + " " + str(it.get("description", "")).lower() + " " + str(it.get("location", "")).lower())]

        # Debug logging: show local data shape
        try:
            print(f"[db_actions] Returning {len(mapped)} local items")
            if mapped:
                first = mapped[0]
                print(f"[db_actions] first local item type={type(first)} keys={list(first.keys())}")
        except Exception:
            pass

        return mapped


def update_item(item_id, updates):
    if is_online():
        res = supabase.table("items").update(updates).eq("id", item_id).execute()
        # If update succeeded, reflect changes locally
        try:
            # find local record by remote id and mark synced/update
            # note: item_id here is remote id in online mode
            local_row = local_db.get_item_by_remote_id(item_id)
            if local_row:
                # apply updates locally
                local_db.update_item(local_row["local_id"], **updates)
                local_db.mark_synced(local_row["local_id"])
        except Exception:
            pass
        return res
    else:
        # item_id is expected to be the local_id when offline
        local_db.update_item(item_id, **updates)
        local_db.log_change("items", item_id, "update", updates)
        return {"status": "offline", "message": "Item updated locally", "local_id": item_id}


def delete_item(item_id):
    if is_online():
        res = supabase.table("items").delete().eq("id", item_id).execute()
        # Remove local copy if it exists (remote id == item_id)
        try:
            local_row = local_db.get_item_by_remote_id(item_id)
            if local_row:
                local_db.delete_item(local_row["local_id"])
        except Exception:
            pass
        return res
    else:
        # assume item_id is local_id when offline
        local_db.delete_item(item_id)
        local_db.log_change("items", item_id, "delete", None)
        return {"status": "offline", "message": "Item deleted locally", "local_id": item_id}


def sync_all(user_id):
    """Push local changes to remote then pull remote updates for the user.
    Returns dict with push/pull results (may be partial on errors).
    """
    sm = SyncManager(local_db, supabase)
    # push local changes first
    try:
        sm.push_changes()
    except Exception as e:
        push_err = e
    else:
        push_err = None

    # then pull remote changes
    try:
        pulled = sm.pull_changes(user_id)
    except Exception as e:
        return {"push_error": push_err, "pull_error": e, "pulled": None}

    return {"push_error": push_err, "pull_error": None, "pulled": pulled}
