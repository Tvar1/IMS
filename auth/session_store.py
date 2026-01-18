import json
import base64
from pathlib import Path
import os

class SessionStore:
    def __init__(self, session_file="auth_cache.json"):
        self.session_file = session_file
        self._ensure_directory()

    def _ensure_directory(self):
        """Ensure the directory for the session file exists"""
        session_dir = Path(self.session_file).parent
        session_dir.mkdir(parents=True, exist_ok=True)

    def save(self, session_data):
        """Save session data atomically"""
        if not session_data:
            return False

        # Normalize session_data to a plain dict so it's JSON serializable
        normalized = {}
        try:
            # If it's already a dict-like object, try to pull known keys
            if isinstance(session_data, dict):
                normalized["access_token"] = session_data.get("access_token")
                normalized["refresh_token"] = session_data.get("refresh_token")
                normalized["expires_at"] = session_data.get("expires_at") or session_data.get("expiresAt")
                # Preserve optional user info if present (used for offline login)
                if session_data.get("user_id"):
                    normalized["user_id"] = session_data.get("user_id")
                if session_data.get("email"):
                    normalized["email"] = session_data.get("email")
            else:
                # Try attribute access (common for SDK session objects)
                access = getattr(session_data, "access_token", None) or getattr(session_data, "accessToken", None)
                refresh = getattr(session_data, "refresh_token", None) or getattr(session_data, "refreshToken", None)
                expires = getattr(session_data, "expires_at", None) or getattr(session_data, "expiresAt", None)
                # Some SDKs nest session in .session or .data
                if not access and hasattr(session_data, "session"):
                    nested = getattr(session_data, "session")
                    access = access or getattr(nested, "access_token", None) or (nested.get("access_token") if isinstance(nested, dict) else None)
                    refresh = refresh or getattr(nested, "refresh_token", None) or (nested.get("refresh_token") if isinstance(nested, dict) else None)
                    expires = expires or getattr(nested, "expires_at", None) or (nested.get("expires_at") if isinstance(nested, dict) else None)

                normalized["access_token"] = access
                normalized["refresh_token"] = refresh
                normalized["expires_at"] = expires

            # Ensure we have the minimal required fields
            if not normalized.get("access_token") or not normalized.get("refresh_token"):
                print("[session_store] Session data missing tokens, not saving")
                return False

            # Write to temp file first then rename for atomic operation
            temp_file = self.session_file + ".tmp"
            with open(temp_file, "w") as f:
                json.dump(normalized, f)
            os.replace(temp_file, self.session_file)
            return True
        except Exception as e:
            print(f"[session_store] Failed to save session: {e}")
            return False

    def load(self):
        """Load session data if it exists and is valid"""
        try:
            if not os.path.exists(self.session_file):
                return None

            # Check if file is empty
            if os.path.getsize(self.session_file) == 0:
                os.remove(self.session_file)
                return None

            with open(self.session_file, "r") as f:
                session = json.load(f)

            # Validate basic session structure
            if not isinstance(session, dict) or not session.get("access_token") or not session.get("refresh_token"):
                os.remove(self.session_file)
                return None

            # Enrich with user info if missing by decoding JWT (no network needed)
            try:
                if (not session.get("email") or not session.get("user_id")) and session.get("access_token"):
                    parts = session["access_token"].split(".")
                    if len(parts) >= 2:
                        # Base64url decode the JWT payload
                        payload_b64 = parts[1]
                        padding = '=' * (-len(payload_b64) % 4)
                        payload_json = base64.urlsafe_b64decode((payload_b64 + padding).encode()).decode()
                        payload = json.loads(payload_json)
                        email = payload.get("email") or (payload.get("user_metadata", {}) or {}).get("email")
                        sub = payload.get("sub") or payload.get("user_id")
                        updated = False
                        if email and not session.get("email"):
                            session["email"] = email
                            updated = True
                        if sub and not session.get("user_id"):
                            session["user_id"] = sub
                            updated = True
                        if updated:
                            # persist enriched session
                            with open(self.session_file, "w") as wf:
                                json.dump(session, wf)
            except Exception:
                # Best effort enrichment; ignore failures
                pass

            return session

        except (json.JSONDecodeError, Exception) as e:
            print(f"[session_store] Failed to load session: {e}")
            try:
                os.remove(self.session_file)
            except Exception:
                pass
            return None

    def clear(self):
        """Remove the session file"""
        try:
            if os.path.exists(self.session_file):
                os.remove(self.session_file)
            return True
        except Exception:
            return False
