"""
=========================================================
Learning Report Automation

Module:
    excel_safety.py

Purpose:
    The one way a value from outside - a participant's name or
    email, a company name, a Zoom display name, a roster row,
    anything a person or an uploaded file supplied - is written
    into a workbook cell (F2 in REVIEW_2026-09.md).

    openpyxl guesses a cell's type from its value: a string
    starting with "=" becomes a FORMULA, which Excel evaluates on
    open (a Zoom attendee named =HYPERLINK("https://...","Open")
    becomes a live link in a sheet staff open), and a string that
    looks like an error code ("#N/A") becomes an error cell. The
    cell stays a formula even though the value was only ever
    meant as text.

    write_cell()/set_cell() store every string as a plain string
    cell instead, whatever it starts with - "=", "+", "-", "@",
    a tab or a carriage return included. Nothing is added to the
    text: no leading apostrophe, no quotePrefix style, so the cell
    shows exactly the original characters. Numbers, dates and None
    are written unchanged.

    One limit, from the file format rather than this code: a
    carriage return is stored as a raw character, and the XML
    parsers Excel and LibreOffice use read a raw CR back as a line
    feed. A value starting with "\r" is still stored as text,
    never run, but shows with a line break where the CR was.

    Only for values from outside. The report layout's own
    formulas (the Total/Grand Total SUMs in
    lr/reports/company_report.py) are written directly and must
    stay formulas.

Version:
    v1.0.0

Author:
    Krishna Sharma
=========================================================
"""

from openpyxl.cell.cell import TYPE_STRING


def set_cell(cell, value):
    """Assigns value to an existing cell, keeping any string as
    text. Returns the cell."""

    cell.value = value

    if isinstance(value, str):
        # Assigning first lets openpyxl validate and clean the
        # string as usual; this then overrides its type guess.
        cell.data_type = TYPE_STRING

    return cell


def write_cell(worksheet, row: int, column: int, value):
    """worksheet.cell(row=..., column=..., value=...), but a string
    is always stored as text. Returns the cell, for styling."""

    return set_cell(worksheet.cell(row=row, column=column), value)
