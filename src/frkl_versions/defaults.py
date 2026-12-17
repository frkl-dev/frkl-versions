"""Filesystem locations for data bundled with the frkl-versions package."""

import sys
from pathlib import Path

if hasattr(sys, "_MEIPASS"):
    # Running from a PyInstaller bundle: package data is unpacked under the
    # bundle's temp dir instead of living next to this file.
    PACKAGE_MODULE_BASE_FOLDER = Path(sys._MEIPASS) / "frkl_versions"
else:
    PACKAGE_MODULE_BASE_FOLDER = Path(__file__).parent

RESOURCES_FOLDER = PACKAGE_MODULE_BASE_FOLDER / "resources"
