"""
=========================================================
Learning Report Automation

Module:
    report_metadata.py

Purpose:
    Defines the ReportMetadata object used throughout
    the application.

Version:
    v1.4.0

Author:
    Krishna Sharma
=========================================================
"""

from dataclasses import dataclass


@dataclass
class ReportMetadata:
    """
    Stores metadata extracted from a Zoom report.
    """

    topic: str

    technology: str

    cohort: str

    phase: str

    session: str

    month: str

    year: str

    meeting_id: str

    actual_start: str

    duration: int

    # Set when the Topic named a different month from the one the
    # meeting actually ran in, and month/year above were taken from
    # the meeting date instead. Empty when the two agreed.
    month_note: str = ""