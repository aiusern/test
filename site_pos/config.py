"""Application-wide settings: name, version and where data is stored."""
from __future__ import annotations

import os
import sys

APP_NAME = "Site POS"
APP_VERSION = "1.0.0"

# Password used to lock the sheets inside the Excel file so they can be viewed
# but not edited in Excel. Change it here (or with the environment variable)
# before first use if you want your own.
SHEET_PASSWORD = os.environ.get("SITE_POS_SHEET_PASSWORD", "SitePOS#Locked")


def app_dir() -> str:
    """Folder the app runs from (works for `python main.py` and a PyInstaller .exe)."""
    if getattr(sys, "frozen", False):
        return os.path.dirname(sys.executable)
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


DATA_DIR = os.environ.get("SITE_POS_DATA_DIR") or os.path.join(app_dir(), "data")
