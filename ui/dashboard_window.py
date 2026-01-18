import os
from PyQt6.QtWidgets import (
    QMainWindow, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
    QPushButton, QMessageBox, QHBoxLayout, QLineEdit, QDialog, QFormLayout, QHeaderView
)
from PyQt6.QtCore import Qt
from supabase import create_client
from dotenv import load_dotenv
from database.db_actions import get_items, add_item, update_item, delete_item, get_cached_session


load_dotenv()

SUPABASE_URL = os.getenv("SUPABASE_URL")
SUPABASE_KEY = os.getenv("SUPABASE_KEY")
supabase = create_client(SUPABASE_URL, SUPABASE_KEY) # type: ignore


class ItemDialog(QDialog):
    """Dialog for adding or editing items."""
    def __init__(self, parent=None, item=None):
        super().__init__(parent)
        self.setWindowTitle("Item Details")
        self.item = item
        layout = QFormLayout()

        self.name_input = QLineEdit()
        self.desc_input = QLineEdit()
        self.qty_input = QLineEdit()
        self.loc_input = QLineEdit()

        if item:
            self.name_input.setText(item.get("name", ""))
            self.desc_input.setText(item.get("description", ""))
            self.qty_input.setText(str(item.get("quantity", 0)))
            self.loc_input.setText(item.get("location", ""))

        layout.addRow("Name:", self.name_input)
        layout.addRow("Description:", self.desc_input)
        layout.addRow("Quantity:", self.qty_input)
        layout.addRow("Location:", self.loc_input)

        # Buttons
        button_layout = QHBoxLayout()
        self.save_button = QPushButton("Save")
        self.cancel_button = QPushButton("Cancel")
        button_layout.addWidget(self.save_button)
        button_layout.addWidget(self.cancel_button)
        layout.addRow(button_layout)

        self.save_button.clicked.connect(self.accept)
        self.cancel_button.clicked.connect(self.reject)

        self.setLayout(layout)

    def get_data(self):
        """Return dialog input data as a dictionary."""
        return {
            "name": self.name_input.text(),
            "description": self.desc_input.text(),
            "quantity": int(self.qty_input.text() or 0),
            "location": self.loc_input.text()
        }


class DashboardWindow(QMainWindow):
    """Main dashboard window with CRUD table view."""
    def __init__(self, user):
        super().__init__()
        print(f"[ui][dashboard] __init__ with user={user}")
        try:
            self.user = user
            # user may be a SimpleNamespace or dict-like; attempt to read email safely
            user_email = getattr(user, "email", None) if not isinstance(user, dict) else user.get("email")
            self.setWindowTitle(f"Inventory Dashboard - {user_email}")
            self.setGeometry(300, 150, 900, 500)
            print(f"[ui][dashboard] Initialized for user {user_email}")
        except Exception as e:
            print(f"[ui][dashboard] Warning: failed to read user info for title: {e}")
            # Still continue with a generic title
            self.user = user
            self.setWindowTitle("Inventory Dashboard")
            self.setGeometry(300, 150, 900, 500)

        # Layout setup
        central_widget = QWidget()
        self.setCentralWidget(central_widget)
        layout = QVBoxLayout()


        #Search Bar
        search_layout = QHBoxLayout()
        self.search_input = QLineEdit()
        self.search_input.setPlaceholderText("Search items by name, description, or location...")
        self.search_input.returnPressed.connect(self.search_items)

        search_button = QPushButton("Search")
        search_button.clicked.connect(self.search_items)

        clear_button = QPushButton("Clear")
        clear_button.clicked.connect(self.clear_search)

        search_layout.addWidget(self.search_input)
        search_layout.addWidget(search_button)
        search_layout.addWidget(clear_button)

        layout.addLayout(search_layout)        


        # Action buttons
        button_layout = QHBoxLayout()
        self.add_button = QPushButton("Add Item")
        self.edit_button = QPushButton("Edit Item")
        self.delete_button = QPushButton("Delete Item")
        self.refresh_button = QPushButton("Refresh")

        button_layout.addWidget(self.add_button)
        button_layout.addWidget(self.edit_button)
        button_layout.addWidget(self.delete_button)
        button_layout.addWidget(self.refresh_button)
        layout.addLayout(button_layout)

        # Table setup
        self.table = QTableWidget()
        layout.addWidget(self.table)
        central_widget.setLayout(layout)

        # Connect button actions
        self.add_button.clicked.connect(self.add_item)
        self.edit_button.clicked.connect(self.edit_item)
        self.delete_button.clicked.connect(self.delete_item)
        self.refresh_button.clicked.connect(self.load_data)

        # Defer loading initial data until the event loop starts so the window
        # can appear immediately; load_data may perform network calls.
        try:
            from PyQt6.QtCore import QTimer
            QTimer.singleShot(0, self._load_initial_data)
        except Exception as e:
            print(f"[ui][dashboard] Failed to schedule initial load: {e}")

        self.logout_button = QPushButton("Logout")
        self.logout_button.clicked.connect(self.logout_user)
        layout.addWidget(self.logout_button, alignment=Qt.AlignmentFlag.AlignRight)
        # Note: QMainWindow uses a central widget; do not call setLayout on QMainWindow

    def logout_user(self):
        try:
            supabase.auth.sign_out()
            QMessageBox.information(self, "Logged Out", "You have been logged out successfully.")
            
            # Import here to avoid circular import errors
            from main import LoginWindow  
            
            self.login_window = LoginWindow()
            self.login_window.show()
            self.close()

        except Exception as e:
            QMessageBox.warning(self, "Logout Failed", f"An error occurred: {e}")

    def load_data(self, query: str = ""):
        try:
            data = get_items(self.user.id, query)
            self.display_table(data)
        except Exception as e:
            QMessageBox.critical(self, "Error Loading Data", str(e))

    def _load_initial_data(self):
        try:
            print("[ui][dashboard] Loading initial data (deferred)")
            self.load_data()
            print("[ui][dashboard] Initial data loaded")
        except Exception as e:
            print(f"[ui][dashboard] Error loading initial data: {e}")
            try:
                QMessageBox.warning(self, "Data Load", f"Could not load initial data: {e}")
            except Exception:
                print("[ui][dashboard] Could not show data load warning dialog")

    def display_table(self, data):
        """Display Supabase data in the QTableWidget."""
        # Debug: log incoming data shape
        try:
            try:
                print(f"[ui][dashboard] display_table called with {len(data) if data is not None else 0} items")
                if data and len(data) > 0:
                    first = data[0]
                    if isinstance(first, dict):
                        print(f"[ui][dashboard] first item keys: {list(first.keys())}")
                    else:
                        print(f"[ui][dashboard] first item type: {type(first)}")
            except Exception:
                pass
            import traceback
            # Define required display columns and their defaults
            display_columns = {
                "id": lambda r: str(r.get("id", r.get("local_id", ""))),
                "name": lambda r: str(r.get("name", "")),
                "description": lambda r: str(r.get("description", "")),
                "quantity": lambda r: str(r.get("quantity", "0")),
                "location": lambda r: str(r.get("location", ""))
            }
            
            # Set up table structure
            self._columns = list(display_columns.keys())
            self.table.setColumnCount(len(self._columns))
            self.table.setHorizontalHeaderLabels(self._columns)
            self.table.setRowCount(len(data) if data else 0)
            
            # Populate data if we have any
            if data and len(data) > 0:
                for row_idx, record in enumerate(data):
                    # Ensure record is a dict (robust conversion)
                    if isinstance(record, dict):
                        record_dict = record
                    else:
                        # Try common conversions
                        try:
                            # Some lib objects provide to_dict()
                            if hasattr(record, "to_dict"):
                                record_dict = record.to_dict()
                            else:
                                # vars() works on objects with __dict__
                                record_dict = dict(vars(record))
                        except Exception:
                            # Last resort: iterate attributes
                            try:
                                record_dict = {k: getattr(record, k) for k in dir(record) if not k.startswith("_")}
                            except Exception:
                                record_dict = {}
                    
                    # Add each column using the display formatters
                    for col_idx, col_name in enumerate(self._columns):
                        formatter = display_columns.get(col_name, lambda r: str(r.get(col_name, "")))
                        try:
                            value = formatter(record_dict)
                        except Exception:
                            value = str(record_dict.get(col_name, ""))
                        self.table.setItem(row_idx, col_idx, QTableWidgetItem(value))
                print(f"[ui][dashboard] Displayed {len(data)} items")
            else:
                print("[ui][dashboard] No items to display")
            
            # Set up column sizes
            header = self.table.horizontalHeader()
            if header:
                for i, col_name in enumerate(self._columns):
                    if col_name in ("description", "location"):
                        header.setSectionResizeMode(i, QHeaderView.ResizeMode.Stretch)
                    else:
                        header.setSectionResizeMode(i, QHeaderView.ResizeMode.ResizeToContents)
                
        except Exception as e:
            print(f"[ui][dashboard] Error displaying table data: {e}")
            traceback.print_exc()
            QMessageBox.warning(self, "Display Error", "There was an error displaying the data. The table may be incomplete.")
        # header resizing handled above when header is present
        

    def add_item(self):
        dialog = ItemDialog(self)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            try:
                data = dialog.get_data()
                # Get user id safely
                user_id = getattr(self.user, "id", None) if not isinstance(self.user, dict) else self.user.get("id")
                if not user_id:
                    raise ValueError("Could not determine user id")
                try:
                    add_item(user_id, data["name"], data["description"], data["quantity"], data["location"])
                    self.load_data()
                except Exception as e:
                    QMessageBox.critical(self, "Error Adding Item", str(e))
            except Exception as e:
                QMessageBox.critical(self, "Error", f"Failed to get item data: {str(e)}")


    def edit_item(self):
        """Open edit dialog and update the selected item (online or offline)."""
        row = self.table.currentRow()
        if row == -1:
            QMessageBox.warning(self, "Select Item", "Please select an item to edit.")
            return

        # Read values safely by column name (avoid index assumptions)
        cols = getattr(self, "_columns", [
            (self.table.horizontalHeaderItem(i).text() if self.table.horizontalHeaderItem(i) else f"col{i}")
            for i in range(self.table.columnCount())
        ])
        def cell_text(r, col_name):
            try:
                idx = cols.index(col_name)
            except ValueError:
                return ""
            item = self.table.item(r, idx)
            return item.text() if item else ""

        try:
            item_id = int(cell_text(row, "id") or 0)
        except Exception:
            item_id = 0

        item_data = {
            "id": item_id,
            "user_id": getattr(self.user, "id", None) if not isinstance(self.user, dict) else self.user.get("id"),
            "name": cell_text(row, "name"),
            "description": cell_text(row, "description"),
            "quantity": int(cell_text(row, "quantity") or 0),
            "location": cell_text(row, "location"),
        }

        dialog = ItemDialog(self, item=item_data)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            updated = dialog.get_data()
            try:
                response = update_item(item_data["id"], updated)
                if isinstance(response, dict) and response.get("status") == "offline":
                    QMessageBox.information(
                        self, "Offline Update",
                        "Item updated locally and will sync when online."
                    )
                self.load_data()
            except Exception as e:
                QMessageBox.critical(self, "Error Updating Item", str(e))

    def delete_item(self):
        """Delete the selected item (online or offline)."""
        row = self.table.currentRow()
        if row == -1:
            QMessageBox.warning(self, "Select Item", "Please select an item to delete.")
            return

        # Get id safely
        cols = getattr(self, "_columns", [
            (self.table.horizontalHeaderItem(i).text() if self.table.horizontalHeaderItem(i) else f"col{i}")
            for i in range(self.table.columnCount())
        ])
        try:
            id_idx = cols.index("id")
            id_item = self.table.item(row, id_idx)
            item_id = int(id_item.text()) if id_item else None
        except Exception:
            QMessageBox.critical(self, "Error", "Could not determine item id to delete.")
            return
        confirm = QMessageBox.question(
            self,
            "Confirm Delete",
            f"Are you sure you want to delete item #{item_id}?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No
        )

        if confirm == QMessageBox.StandardButton.Yes:
            try:
                response = delete_item(item_id)
                if isinstance(response, dict) and response.get("status") == "offline":
                    QMessageBox.information(
                        self, "Offline Delete",
                        "Item deleted locally and will sync when online."
                    )
                self.load_data()
            except Exception as e:
                QMessageBox.critical(self, "Error Deleting Item", str(e))

    def search_items(self):
        """Triggered when user clicks Search or presses Enter."""
        query = self.search_input.text().strip()
        self.load_data(query)

    def clear_search(self):
        """Clear the search input and reload all data."""
        self.search_input.clear()
        self.load_data()




