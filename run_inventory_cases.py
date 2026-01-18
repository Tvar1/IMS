# tests/run_inventory_cases.py
import argparse
import os
import tempfile
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtWidgets import QApplication  # noqa: E402

from database import db_actions  # noqa: E402
from database.local_db import LocalDB  # noqa: E402
from ui.dashboard_window import DashboardWindow  # noqa: E402


class InventoryTestRunner:
    def __init__(self, report_path: Path) -> None:
        self.report_path = report_path
        self.results = []
        self.user_id = "5a3cf7b7-ba6f-42ed-bd14-21381172d164"
        self._original_local_db = db_actions.local_db
        self._original_is_online = db_actions.is_online
        self._tmpdir = tempfile.TemporaryDirectory()
        test_db_path = Path(self._tmpdir.name) / "inventory.db"
        db_actions.local_db = LocalDB(test_db_path)
        db_actions.is_online = lambda: False  # stay offline for deterministic runs
        self.app = QApplication.instance() or QApplication([])
        self.window = DashboardWindow(SimpleNamespace(id=self.user_id, email="tristanchurch123@gmail.com"))
        self.window.load_data()

    def teardown(self) -> None:
        db_actions.local_db.conn.close()
        db_actions.local_db = self._original_local_db
        db_actions.is_online = self._original_is_online
        self._tmpdir.cleanup()

    def _gui_rows(self, query: str = ""):
        self.window.load_data(query)
        headers = [
            (self.window.table.horizontalHeaderItem(i).text() if self.window.table.horizontalHeaderItem(i) else f"col{i}")
            for i in range(self.window.table.columnCount())
        ]
        rows = []
        for r in range(self.window.table.rowCount()):
            row_data = {}
            for c, header in enumerate(headers):
                item = self.window.table.item(r, c)
                row_data[header] = item.text() if item else ""
            rows.append(row_data)
        return rows

    def _db_items(self):
        return db_actions.local_db.get_items(self.user_id)

    def _items_by_name(self, name):
        return [row for row in self._db_items() if row.get("name") == name]

    def run_case(self, case_id, fn):
        try:
            passed, detail = fn()
        except Exception as exc:
            passed, detail = False, f"Raised exception: {exc}"
        self.results.append({"case": case_id, "status": "PASS" if passed else "FAIL", "detail": detail})

    # TC01
    def add_valid_item(self):
        payload = {"name": "TC01-Widget", "desc": "valid item", "qty": 5, "loc": "Shelf A"}
        db_actions.add_item(self.user_id, **payload)
        db_match = self._items_by_name(payload["name"])
        gui_match = [row for row in self._gui_rows() if row.get("name") == payload["name"]]
        ok = bool(db_match) and bool(gui_match)
        detail = f"DB rows: {len(db_match)}, GUI rows: {len(gui_match)}"
        return ok, detail

    # TC02
    def add_duplicate_name(self):
        name = "TC02-Duplicate"
        for idx in range(2):
            db_actions.add_item(self.user_id, name=name, desc=f"dup #{idx}", qty=idx + 1, loc="Rack 2")
        matches = self._items_by_name(name)
        gui_matches = [row for row in self._gui_rows() if row.get("name") == name]
        detail = f"duplicates in DB={len(matches)}, GUI={len(gui_matches)} (capture QMessageBox.warning in UI to assert warning text)"
        return len(matches) == 2 and len(gui_matches) == 2, detail

    # TC03
    def edit_quantity(self):
        original = db_actions.add_item(self.user_id, name="TC03-EditMe", desc="qty edit", qty=3, loc="Cart")
        local_id = original.get("local_id") or self._items_by_name("TC03-EditMe")[0]["local_id"]
        new_qty = 11
        db_actions.update_item(local_id, {"quantity": new_qty})
        db_row = db_actions.local_db.get_item_by_local_id(local_id)
        gui_row = next((row for row in self._gui_rows() if row.get("id") == str(local_id)), {})
        ok = db_row and db_row.get("quantity") == new_qty and gui_row.get("quantity") == str(new_qty)
        detail = f"DB quantity={db_row.get('quantity') if db_row else 'missing'}, GUI quantity={gui_row.get('quantity')}"
        return bool(ok), detail

    # TC04
    def delete_item(self):
        db_actions.add_item(self.user_id, name="TC04-ToDelete", desc="remove me", qty=1, loc="Bin X")
        target = self._items_by_name("TC04-ToDelete")[0]
        db_actions.delete_item(target["local_id"])
        still_in_db = self._items_by_name("TC04-ToDelete")
        still_in_gui = [row for row in self._gui_rows() if row.get("name") == "TC04-ToDelete"]
        ok = not still_in_db and not still_in_gui
        detail = f"DB rows remaining={len(still_in_db)}, GUI rows remaining={len(still_in_gui)}"
        return ok, detail

    # TC05
    def search_keyword(self):
        db_actions.add_item(self.user_id, name="TC05-Needle", desc="search target", qty=2, loc="Locker")
        db_actions.add_item(self.user_id, name="TC05-Haystack", desc="noise item", qty=2, loc="Locker")
        gui_rows = self._gui_rows("needle")
        names = {row.get("name") for row in gui_rows}
        ok = names == {"TC05-Needle"}
        detail = f"Search returned names={sorted(names)}"
        return ok, detail

    def write_report(self):
        timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        lines = [f"Inventory regression run at {timestamp}", ""]
        for result in self.results:
            lines.append(f"{result['case']} :: {result['status']} :: {result['detail']}")
        self.report_path.parent.mkdir(parents=True, exist_ok=True)
        self.report_path.write_text("\n".join(lines) + "\n", encoding="utf-8")

    def run(self):
        self.run_case("TC01", self.add_valid_item)
        self.run_case("TC02", self.add_duplicate_name)
        self.run_case("TC03", self.edit_quantity)
        self.run_case("TC04", self.delete_item)
        self.run_case("TC05", self.search_keyword)
        self.write_report()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--report", default="reports/inventory_cases.txt")
    args = parser.parse_args()
    runner = InventoryTestRunner(Path(args.report))
    try:
        runner.run()
    finally:
        runner.teardown()


if __name__ == "__main__":
    main()
