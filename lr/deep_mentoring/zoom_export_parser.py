"""
=========================================================
Learning Report Automation

Module:
    lr/deep_mentoring/zoom_export_parser.py

Purpose:
    Reads a Deep Mentoring Zoom participant export. These are
    a different shape from the monthly report's Zoom export:
    no "Attendee Details" banner row, and a narrower column set
    (Name (original name), Email, Total duration (minutes),
    Guest). lr/parsers/zoom_parser.py deliberately isn't
    loosened to accept both - that risks either parser silently
    misreading a file meant for the other if the two shapes
    ever partially overlap.

Version:
    v1.0.0

Author:
    Krishna Sharma
=========================================================
"""

from pathlib import Path

import pandas as pd

from lr.deep_mentoring.constants import DM_ZOOM_COLUMNS


class DeepMentoringZoomParser:
    """Reads a Deep Mentoring Zoom participant export CSV."""

    REQUIRED_COLUMNS = list(DM_ZOOM_COLUMNS.values())

    @staticmethod
    def load(file_path: Path) -> pd.DataFrame:

        df = pd.read_csv(file_path)

        missing = [
            column
            for column in DeepMentoringZoomParser.REQUIRED_COLUMNS
            if column not in df.columns
        ]

        if missing:

            raise ValueError(f"Missing required columns: {missing}")

        df = df[DeepMentoringZoomParser.REQUIRED_COLUMNS].copy()

        name_column = DM_ZOOM_COLUMNS["name"]
        email_column = DM_ZOOM_COLUMNS["email"]
        minutes_column = DM_ZOOM_COLUMNS["minutes"]
        guest_column = DM_ZOOM_COLUMNS["guest"]

        df[name_column] = df[name_column].astype(str).str.strip()

        # Some rows (the DM-AI-08 name-only test file) have no
        # email at all - fillna before casting so a NaN becomes
        # "" rather than the literal string "nan".
        df[email_column] = (
            df[email_column]
            .fillna("")
            .astype(str)
            .str.strip()
            .str.lower()
        )

        df[minutes_column] = pd.to_numeric(
            df[minutes_column], errors="coerce"
        ).fillna(0).astype(int)

        df[guest_column] = df[guest_column].fillna("").astype(str).str.strip()

        return df.reset_index(drop=True)
