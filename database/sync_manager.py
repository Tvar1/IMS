import json
from datetime import datetime


class SyncManager:
    def __init__(self, local_db, supabase_client):
        self.db = local_db
        self.supabase = supabase_client

    # ---------- PUSH CHANGES ----------
    def push_changes(self):
        unsynced = self.db.get_unsynced_changes()
        print(f"[SyncManager] Found {len(unsynced)} unsynced changes")
        if not unsynced:
            return

        synced_ids = []

        for change in unsynced:
            op = change["operation"]
            data = json.loads(change["data_snapshot"]) if change["data_snapshot"] else {}
            local_id = change["record_local_id"]
            print(f"[SyncManager] Syncing change id={change['id']} op={op} local_id={local_id}")
            try:
                if op == "insert":
                    res = self._push_insert(local_id, data)
                elif op == "update":
                    res = self._push_update(local_id, data)
                elif op == "delete":
                    res = self._push_delete(local_id)
                else:
                    res = None

                print(f"[SyncManager] Result for change id={change['id']}: {getattr(res, 'data', res)}")
                # Only mark as synced when the remote operation looks successful
                success = False
                if res is None:
                    # treat None as success for local-only deletes
                    success = True
                else:
                    status = getattr(res, 'status_code', None)
                    data = getattr(res, 'data', None)
                    if status and status in (200, 201):
                        success = True
                    elif data:
                        success = True

                if success:
                    synced_ids.append(change["id"])
                else:
                    print(f"[SyncManager] Remote operation did not indicate success for change id={change['id']}; leaving it for retry")
            except Exception as e:
                # Log and continue -- don't stop the whole run on a single record
                print(f"[SyncManager] Error syncing record {local_id}: {e}")

        if synced_ids:
            self.db.clear_synced_changes(synced_ids)

    def _push_insert(self, local_id, data):
        row = self.db.get_item_by_local_id(local_id)
        if not row:
            return
        data_to_send = {k: row[k] for k in ("user_id", "name", "description", "quantity", "location", "environment_id") if k in row}
        res = self.supabase.table("items").insert(data_to_send).execute()
        print(f"[SyncManager][_push_insert] sent: {data_to_send} got: {getattr(res, 'data', res)}")
        if getattr(res, "data", None):
            remote_id = res.data[0].get("id")
            if remote_id:
                self.db.set_remote_id_and_synced(local_id, remote_id)
        return res

    def _push_update(self, local_id, data):
        row = self.db.get_item_by_local_id(local_id)
        if not row:
            return
        remote_id = row.get("remote_id")
        data_to_send = data if data else {k: row[k] for k in ("user_id", "name", "description", "quantity", "location", "environment_id") if k in row}

        if not remote_id:
            return self._push_insert(local_id, data_to_send)
        res = self.supabase.table("items").update(data_to_send).eq("id", remote_id).execute()
        print(f"[SyncManager][_push_update] remote_id={remote_id} sent: {data_to_send} got: {getattr(res, 'data', res)}")
        self.db.mark_synced(local_id)
        return res

    def _push_delete(self, local_id):
        row = self.db.get_item_by_local_id(local_id)
        if row and row.get("remote_id"):
            try:
                res = self.supabase.table("items").delete().eq("id", row.get("remote_id")).execute()
                print(f"[SyncManager][_push_delete] remote delete for {row.get('remote_id')} got: {getattr(res, 'data', res)}")
                return res
            except Exception as e:
                # If remote delete fails, don't abort local cleanup but log
                print(f"[SyncManager] Remote delete failed for remote_id {row.get('remote_id')}: {e}")
        # Remove local copy
        self.db.delete_item(local_id)
        return None

    # ---------- PULL REMOTE UPDATES ----------
    def pull_changes(self, user_id):
        last_sync = self.db.get_last_sync_time("items")

        # Fetch remote rows updated since last sync (or recent rows if no last_sync).
        try:
            if last_sync:
                res = self.supabase.table("items").select("*").gte("updated_at", last_sync).limit(2000).execute()
            else:
                res = self.supabase.table("items").select("*").limit(2000).execute()
        except Exception as e:
            print(f"[SyncManager] Failed to pull remote items: {e}")
            return []

        data = getattr(res, 'data', []) or []
        if not data:
            return []

        pulled = []
        for remote_row in data:
            try:
                # Only upsert rows visible to this user: shared environment or owned by user
                env = remote_row.get('environment_id') or 'shared'
                owner = remote_row.get('user_id')
                if env != 'shared' and owner != user_id:
                    continue
                self.db.upsert_remote_item(remote_row)
                pulled.append(remote_row)
            except Exception as e:
                print(f"[SyncManager] Failed to upsert remote row {remote_row}: {e}")

        now = datetime.utcnow().isoformat()
        self.db.update_sync_time("items", now)

        return pulled
