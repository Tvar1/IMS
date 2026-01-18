from auth.session_store import SessionStore
from config.supabase_config import supabase
from utils.network import is_online

class AuthManager:
    def __init__(self, session_file="auth_cache.json"):
        self.session_store = SessionStore(session_file)
        self._restore_session()

    def _restore_session(self):
        """Attempt to restore session from cache"""
        try:
            session = self.session_store.load()
            # Only set the client session if we are online; when offline, avoid
            # invoking Supabase client methods that require network/DNS.
            if session and is_online():
                supabase.auth.set_session(session["access_token"], session["refresh_token"])
        except Exception as e:
            print(f"[auth_manager] Failed to restore session: {e}")

    def _save_session_obj(self, session_obj):
        """Normalize various session object shapes into a plain dict and save via SessionStore."""
        if not session_obj:
            return False
        normalized = {}
        try:
            if isinstance(session_obj, dict):
                normalized["access_token"] = session_obj.get("access_token")
                normalized["refresh_token"] = session_obj.get("refresh_token")
                normalized["expires_at"] = session_obj.get("expires_at") or session_obj.get("expiresAt")
            else:
                # common attribute names
                normalized["access_token"] = getattr(session_obj, "access_token", None) or getattr(session_obj, "accessToken", None)
                normalized["refresh_token"] = getattr(session_obj, "refresh_token", None) or getattr(session_obj, "refreshToken", None)
                normalized["expires_at"] = getattr(session_obj, "expires_at", None) or getattr(session_obj, "expiresAt", None)
                # nested session
                if (not normalized["access_token"] or not normalized["refresh_token"]) and hasattr(session_obj, "session"):
                    nested = getattr(session_obj, "session")
                    if isinstance(nested, dict):
                        normalized["access_token"] = normalized["access_token"] or nested.get("access_token")
                        normalized["refresh_token"] = normalized["refresh_token"] or nested.get("refresh_token")
                        normalized["expires_at"] = normalized["expires_at"] or nested.get("expires_at")
                    else:
                        normalized["access_token"] = normalized["access_token"] or getattr(nested, "access_token", None)
                        normalized["refresh_token"] = normalized["refresh_token"] or getattr(nested, "refresh_token", None)
                        normalized["expires_at"] = normalized["expires_at"] or getattr(nested, "expires_at", None)

            # Also try to capture user info if present on the session_obj
            try:
                user = None
                if isinstance(session_obj, dict):
                    user = session_obj.get("user")
                else:
                    user = getattr(session_obj, "user", None)
                if user:
                    if isinstance(user, dict):
                        normalized["user_id"] = user.get("id")
                        normalized["email"] = user.get("email")
                    else:
                        normalized["user_id"] = getattr(user, "id", None)
                        normalized["email"] = getattr(user, "email", None)
            except Exception:
                pass

            # Save only if we have tokens
            if normalized.get("access_token") and normalized.get("refresh_token"):
                return self.session_store.save(normalized)
        except Exception as e:
            print(f"[auth_manager] _save_session_obj failed: {e}")
        return False

    def sign_in(self, email, password):
        """Sign in and cache session if successful."""
        try:
            response = supabase.auth.sign_in_with_password({"email": email, "password": password})
            if response and getattr(response, "user", None):
                # Normalize and save session
                self._save_session_obj(response)
                # Set the session immediately if we have tokens
                if hasattr(response, "session"):
                    sess = response.session
                    if sess.access_token and sess.refresh_token:
                        supabase.auth.set_session(sess.access_token, sess.refresh_token)
                return response
            else:
                print(f"[auth] sign_in failed - no user in response")
                return None
        except Exception as e:
            print(f"[auth] sign_in error: {e}")
            return None
            


    def sign_up(self, email, password):
        """Sign up and cache session if successful"""
        response = supabase.auth.sign_up({"email": email, "password": password})
        if getattr(response, "user", None):
            sess = getattr(response, "session", None) or response
            try:
                self._save_session_obj(sess)
                # set session on client
                access = sess.get("access_token") if isinstance(sess, dict) else getattr(sess, "access_token", None)
                refresh = sess.get("refresh_token") if isinstance(sess, dict) else getattr(sess, "refresh_token", None)
                if access and refresh:
                    supabase.auth.set_session(access, refresh)
            except Exception:
                pass
        return response

    def get_current_session(self):
        """Get current session, prioritizing online state"""
        try:
            if is_online():
                # Try to get current session from server
                session = supabase.auth.get_session()
                if session:
                    # session may be object-like; normalize and save
                    try:
                        self._save_session_obj(session)
                    except Exception:
                        pass
                    return supabase.auth.get_user()

                # If online but no active session from server, try cached tokens
                session = self.session_store.load()
                if session:
                    try:
                        supabase.auth.set_session(session["access_token"], session["refresh_token"])
                        return supabase.auth.get_user()
                    except Exception:
                        pass
            else:
                # Offline: return a minimal user from cached session without
                # calling Supabase client methods.
                session = self.session_store.load()
                if session:
                    user_id = session.get("user_id")
                    email = session.get("email")
                    if user_id or email:
                        return {"id": user_id, "email": email}
        
        except Exception as e:
            print(f"[auth_manager] Failed to get current session: {e}")
        
        return None

    def get_user_id(self):
        """Get current user ID from session"""
        try:
            # Optimize for offline: read directly from cache to avoid any
            # potential network-invoking paths.
            if not is_online():
                session = self.session_store.load()
                if session:
                    return session.get("user_id")

            user = self.get_current_session()
            if not user:
                return None

            # Extract user ID based on response type
            if isinstance(user, dict):
                return user.get("id") or (user.get("user", {}) or {}).get("id")
            return getattr(user, "id", None) or getattr(getattr(user, "user", None), "id", None)

        except Exception as e:
            print(f"[auth_manager] Failed to get user ID: {e}")
            return None

    def sign_out(self):
        """Sign out and clear cached session"""
        try:
            if is_online():
                supabase.auth.sign_out()
            self.session_store.clear()
            return True
        except Exception:
            return False
