import sys
import threading
import time
from PyQt6.QtWidgets import QApplication
from ui.login_window import LoginWindow
from database import db_actions
from auth.auth_manager import AuthManager
import traceback


def _get_current_user_id(auth_manager):
    """Get current user id from the shared AuthManager"""
    return auth_manager.get_user_id()


def _auto_sync_monitor(auth_manager, poll_interval: float = 5.0):
    """Background thread: polls network and triggers sync_all when transitioning online.

    This is intentionally simple: it avoids complex locking and only calls sync when we
    detect a transition from offline->online and a user session exists.
    """
    prev_online = False
    sync_retry_count = 0
    max_retries = 3

    while True:
        try:
            online = db_actions.is_online()
        except Exception:
            online = False

        try:
            if online and not prev_online:
                # Became online - attempt to sync if we have a user
                print("[auto_sync] Online connection detected")
                
                # Try to get user ID with retries
                user_id = None
                retry_count = 0
                while not user_id and retry_count < 3:
                    user_id = _get_current_user_id(auth_manager)
                    if not user_id:
                        retry_count += 1
                        if retry_count < 3:
                            print(f"[auto_sync] Retry {retry_count}/3 getting user session...")
                            time.sleep(1)  # Short delay between retries

                if user_id:
                    try:
                        print(f"[auto_sync] Syncing for user {user_id}")
                        result = db_actions.sync_all(user_id)
                        print(f"[auto_sync] sync_all result: {result}")
                        sync_retry_count = 0  # Reset retry counter on success
                    except Exception as e:
                        sync_retry_count += 1
                        print(f"[auto_sync] Sync attempt {sync_retry_count}/{max_retries} failed: {e}")
                        if sync_retry_count >= max_retries:
                            print("[auto_sync] Max sync retries reached, will try again when connection changes")
                            sync_retry_count = 0  # Reset for next online transition
                else:
                    print("[auto_sync] No valid user session found after retries, skipping sync")

        except Exception as e:
            print(f"[auto_sync] Unexpected error in sync monitor: {e}")
            # Continue running even if we hit an unexpected error
            
        prev_online = online
        time.sleep(poll_interval)


def main():
    # Create a single AuthManager and share it throughout the app
    auth_manager = AuthManager(db_actions.SESSION_FILE)
    db_actions.set_auth_manager(auth_manager)
    # Start background auto-sync monitor
    t = threading.Thread(target=_auto_sync_monitor, args=(auth_manager, 5.0), daemon=True)
    t.start()
    print("[main] Started auto-sync thread")
    # Install global exception hooks to ensure tracebacks are printed to terminal
    def _exhook(exc_type, exc_value, exc_tb):
        print("[main] Uncaught exception:")
        traceback.print_exception(exc_type, exc_value, exc_tb)

    sys.excepthook = _exhook

    # For threads (Python 3.8+), ensure exceptions are printed
    try:
        def _thread_exhook(args):
            print(f"[main] Uncaught thread exception in {args.thread}:")
            traceback.print_exception(args.exc_type, args.exc_value, args.exc_traceback)
        threading.excepthook = _thread_exhook
    except Exception:
        pass
    app = QApplication(sys.argv)
    print("[main] QApplication created")
    window = LoginWindow(auth_manager)
    print("[main] LoginWindow instance created")
    window.show()
    print("[main] Window.show() called — entering event loop")
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
