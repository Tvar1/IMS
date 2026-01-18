from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QLineEdit, QPushButton,
    QLabel, QMessageBox, QHBoxLayout
)
from PyQt6.QtCore import Qt, QTimer
from ui.dashboard_window import DashboardWindow
from database import db_actions
from auth.auth_manager import AuthManager
from types import SimpleNamespace

class LoginWindow(QWidget):
    def __init__(self, auth_manager=None):
        super().__init__()
        self.setWindowTitle("Inventory Manager - Login")
        self.setGeometry(400, 200, 400, 300)
        print("[ui][login] __init__ start")
        # Use injected AuthManager when provided (preferred) to share session state
        self.auth_manager = auth_manager or AuthManager(db_actions.SESSION_FILE)
        print("[ui][login] AuthManager initialized")

        # Defer session restoration until after the event loop starts so the
        # UI can render before any potential blocking network calls.
        QTimer.singleShot(0, self._attempt_restore_session)

    def _attempt_restore_session(self):
        print("[ui][login] attempting session restore")
        try:
            current_user = self.auth_manager.get_current_session()
            print(f"[ui][login] get_current_session returned: {current_user}")
            # Do NOT auto-open the dashboard. Always require the user to sign in
            # on app start. But restore tokens so offline login is possible.
            norm = self._normalize_user(current_user)
            if norm:
                print(f"[ui][login] Cached session found for user: {getattr(norm,'id', None)} (will require sign-in to continue)")
        except Exception as e:
            print(f"[ui][login] session restore failed: {e}")

        self.setup_ui()

    def setup_ui(self):
        layout = QVBoxLayout()

        title = QLabel("Stockroom Inventory Login")
        title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        title.setStyleSheet("font-size: 18px; font-weight: bold; margin-bottom: 10px;")

        self.email_input = QLineEdit()
        self.email_input.setPlaceholderText("Email")

        self.password_input = QLineEdit()
        self.password_input.setPlaceholderText("Password")
        self.password_input.setEchoMode(QLineEdit.EchoMode.Password)

        # Buttons
        btn_layout = QHBoxLayout()
        login_btn = QPushButton("Login")
        signup_btn = QPushButton("Sign Up")

        login_btn.clicked.connect(self.handle_login)
        signup_btn.clicked.connect(self.handle_signup)

        btn_layout.addWidget(login_btn)
        btn_layout.addWidget(signup_btn)

        layout.addWidget(title)
        layout.addWidget(self.email_input)
        layout.addWidget(self.password_input)
        layout.addLayout(btn_layout)

        self.setLayout(layout)



    def handle_signup(self):
        email = self.email_input.text().strip()
        password = self.password_input.text().strip()

        if not email or not password:
            QMessageBox.warning(self, "Error", "Please enter both email and password.")
            return

        try:
            response = self.auth_manager.sign_up(email, password)
            user = self._extract_user_from_response(response)
            if user:
                QMessageBox.information(self, "Success", "Account created successfully! You can now log in.")
            else:
                QMessageBox.warning(self, "Error", "Sign-up failed. Please try again.")
        except Exception as e:
            QMessageBox.critical(self, "Error", f"Sign-up failed: {e}")

    def handle_login(self):
        email = self.email_input.text()
        password = self.password_input.text()

        if not email or not password:
            QMessageBox.warning(self, "Missing Info", "Please enter both email and password.")
            return
            
        is_online = db_actions.is_online()
        try:
            if is_online:
                # Try online login first
                response = self.auth_manager.sign_in(email, password)
                # Special-case password reset response
                if isinstance(response, dict) and response.get("status") == "password_reset_sent":
                    QMessageBox.information(self, "Password Reset", "A password reset email has been sent. Please check your inbox.")
                    return
                user = self._extract_user_from_response(response)
                norm = self._normalize_user(user)
                if norm:
                    self.open_dashboard(norm)
                else:
                    QMessageBox.critical(self, "Login Failed", "Invalid login credentials.")
            else:
                # Offline login - validate against cached session tokens
                stored = None
                try:
                    stored = self.auth_manager.session_store.load()
                except Exception:
                    stored = None

                # Accept offline login when email matches cached session (case-insensitive)
                if stored and stored.get("email") and stored.get("email").strip().lower() == email.strip().lower():
                    # Accept offline login when email matches cached session
                    try:
                        access = stored.get("access_token")
                        refresh = stored.get("refresh_token")
                        # set session locally so app can operate with cached tokens
                        try:
                            from config.supabase_config import supabase as _sup
                            if access and refresh:
                                _sup.auth.set_session(access, refresh)
                        except Exception:
                            pass
                        # open dashboard using cached user info
                        cached_user = None
                        # build a minimal user namespace
                        cached_user = SimpleNamespace(id=stored.get("user_id"), email=stored.get("email"), raw=stored)
                        self.open_dashboard(cached_user)
                        return
                    except Exception as e:
                        QMessageBox.critical(self, "Login Failed", f"Offline login failed: {e}")
                        return
                else:
                    QMessageBox.critical(self, "Login Failed", "Cannot login while offline without a matching cached session. Please connect to the internet.")
        except Exception as e:
            QMessageBox.critical(self, "Login Failed", str(e))

    def open_dashboard(self, user):
        try:
            self.dashboard = DashboardWindow(user)
            self.dashboard.show()
            self.close()
            return True
        except Exception as e:
            # Fail gracefully and show error to user; log to console for debugging
            print(f"[ui] Failed to open dashboard: {e}")
            try:
                QMessageBox.critical(self, "Error", f"Failed to open dashboard: {e}")
            except Exception:
                # If QMessageBox fails (e.g., no event loop), just log
                print("[ui] Could not show error dialog; Qt may not be initialized")
            return False

    def _extract_user_from_response(self, response):
        """Extract a user dict/object from various response shapes."""
        if not response:
            return None
        # If it's a dict with status info, no user
        if isinstance(response, dict) and response.get("status"):
            return None
        # Some SDKs return an object with 'user' attr
        if getattr(response, 'user', None):
            return getattr(response, 'user')
        # Some return dict-like with 'user' key
        if isinstance(response, dict) and response.get('user'):
            return response.get('user')
        # Some clients return the user directly
        return response

    def _normalize_user(self, user_obj):
        """Return a SimpleNamespace with .id and .email if possible, else None."""
        if not user_obj:
            return None
        try:
            if isinstance(user_obj, dict):
                uid = user_obj.get('id') or (user_obj.get('user') and user_obj['user'].get('id'))
                email = user_obj.get('email') or (user_obj.get('user') and user_obj['user'].get('email'))
            else:
                uid = getattr(user_obj, 'id', None) or (getattr(user_obj, 'user', None) and getattr(user_obj.user, 'id', None))
                email = getattr(user_obj, 'email', None) or (getattr(user_obj, 'user', None) and getattr(user_obj.user, 'email', None))
            if not uid:
                return None
            return SimpleNamespace(id=uid, email=email, raw=user_obj)
        except Exception:
            return None
