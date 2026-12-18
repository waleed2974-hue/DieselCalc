"""Driver Diesel Analyzer entry point.

Run from source:   python app.py
Build the .exe:    build.bat
Smoke test:        python app.py --smoke-test
"""

from __future__ import annotations

import argparse
import shutil
import sys
import tempfile
from pathlib import Path

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication, QMessageBox

from ui.main_window import MainWindow
from ui.theme import app_icon


def _parse_args(argv: list[str] | None = None) -> tuple[argparse.Namespace, list[str]]:
    parser = argparse.ArgumentParser(description="Driver Diesel Analyzer")
    parser.add_argument(
        "--db",
        help="Use a specific SQLite database file instead of the AppData default.",
    )
    parser.add_argument(
        "--smoke-test",
        action="store_true",
        help="Start the window, process events and exit (used by the build check).",
    )
    return parser.parse_known_args(argv)


def main(argv: list[str] | None = None) -> int:
    args, qt_args = _parse_args(argv)
    application = QApplication([sys.argv[0], *qt_args])
    application.setStyle("Fusion")
    application.setApplicationName("Driver Diesel Analyzer")
    application.setOrganizationName("DriverDieselAnalyzer")

    icon = app_icon()
    if not icon.isNull():
        application.setWindowIcon(icon)

    if sys.platform == "win32":
        try:  # Keep the taskbar icon separate from python.exe.
            import ctypes

            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(
                "DriverDieselAnalyzer.App"
            )
        except Exception:  # noqa: BLE001 - cosmetic only
            pass

    temp_dir: str | None = None
    db_path = args.db
    if args.smoke_test and not db_path:
        temp_dir = tempfile.mkdtemp(prefix="diesel-smoke-")
        db_path = str(Path(temp_dir) / "smoke.db")

    try:
        window = MainWindow(db_path)
    except Exception as exc:  # noqa: BLE001 - startup must show a readable error
        QMessageBox.critical(
            None,
            "Driver Diesel Analyzer",
            f"The app could not start:\n\n{exc}",
        )
        if temp_dir:
            shutil.rmtree(temp_dir, ignore_errors=True)
        return 1

    window.show()
    if args.smoke_test:
        QTimer.singleShot(1200, application.quit)
        application.exec()
        window.close()
        if temp_dir:
            shutil.rmtree(temp_dir, ignore_errors=True)
        print("SMOKE OK")
        return 0

    result = application.exec()
    if temp_dir:
        shutil.rmtree(temp_dir, ignore_errors=True)
    return result


if __name__ == "__main__":
    raise SystemExit(main())
