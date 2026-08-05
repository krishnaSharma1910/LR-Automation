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