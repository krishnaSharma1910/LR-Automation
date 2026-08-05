"""
=========================================================
Learning Report Automation

Module:
    excel_styles.py

Purpose:
    Shared Excel cell styles used when writing the
    Learning Report workbook.

Version:
    v1.0.0

Author:
    Krishna Sharma
=========================================================
"""

from openpyxl.styles import PatternFill


# Marks a cell whose attendance value was filled in by
# automatic email reconciliation (e.g. a typo'd Zoom email
# matched to a registered participant by username) rather
# than a direct email match, so it can be manually verified.
CORRECTED_FILL = PatternFill(
    start_color="FFFF00",
    end_color="FFFF00",
    fill_type="solid"
)
