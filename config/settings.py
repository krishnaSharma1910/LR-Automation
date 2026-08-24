"""
=========================================================
Learning Report Automation

Module:
    settings.py

Purpose:
    Stores global project configuration including
    directory paths and application metadata.

Version:
    v1.0.0

Author:
    Krishna Sharma
=========================================================
"""

from pathlib import Path


# =========================================================
# Project Information
# =========================================================

PROJECT_NAME = "Learning Report Automation"
VERSION = "1.0.0"


# =========================================================
# Root Directory
# =========================================================

ROOT_DIR = Path(__file__).resolve().parent.parent


# =========================================================
# Data Directories
# =========================================================

DATA_DIR = ROOT_DIR / "data"

INPUT_DIR = DATA_DIR / "input"

MASTER_DIR = DATA_DIR / "master"

OUTPUT_DIR = DATA_DIR / "output"

LOG_DIR = DATA_DIR / "logs"

DB_DIR = DATA_DIR / "db"

# Staging area for files uploaded through the API (lr/api) -
# kept separate from INPUT_DIR, which is the manual single-file
# CLI drop-in spot, so an API upload can never collide with
# something a person is doing by hand in the terminal at the
# same time.
UPLOAD_DIR = DATA_DIR / "uploads"


# =========================================================
# Supported File Types
# =========================================================

SUPPORTED_EXCEL = [".xlsx", ".xls"]

SUPPORTED_CSV = [".csv"]


# =========================================================
# Create Required Directories Automatically
# =========================================================

for directory in [
    DATA_DIR,
    INPUT_DIR,
    MASTER_DIR,
    OUTPUT_DIR,
    LOG_DIR,
    DB_DIR,
    UPLOAD_DIR
]:
    directory.mkdir(parents=True, exist_ok=True)