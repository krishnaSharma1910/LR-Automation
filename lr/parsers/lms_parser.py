"""
=========================================================
Learning Report Automation

Module:
    lms_parser.py

Purpose:
    Reads the LMS engagement export and reduces it to
    attendance rows in the same shape ZoomParser produces
    (Email + minutes), so it can flow through the existing
    attendance pipeline unchanged.

    The LMS export is structurally different from a Zoom
    report: no metadata block, one row per (participant,
    module) rather than one row per session, and each export
    already represents one reporting month's cumulative
    engagement in full - it spans multiple cohorts, so rows
    are scoped down to a single cohort via the "Batch Name"
    column (which also carries the company, matched further
    downstream against Participant_Master).

    The "Module" column's text sometimes includes a month
    name (e.g. "... Block Chain - June 2026"), but that names
    which lecture/content the participant engaged with, not
    when they engaged with it - it is not a reliable signal
    for scoping rows to a reporting period and is deliberately
    not used for filtering.

    The export always carries a "Duration (HH:mm:ss)" column.
    Earlier exports also carried an "In Minutes" column that
    was filled in by hand from an Excel formula converting
    that duration - more recent exports (e.g. August 2026)
    stopped including it, so it's now derived here instead,
    the same way the manual formula did: total duration
    seconds / 60, rounded half up.

Version:
    v1.2.0

Author:
    Krishna Sharma
=========================================================
"""

import math
import re
from pathlib import Path

import pandas as pd

from config.schema import ZOOM_COLUMNS


class LMSParser:
    """
    Reads and scopes the LMS engagement export.
    """

    REQUIRED_COLUMNS = ["Name", "Email", "Batch Name", "Module"]

    DURATION_COLUMN = "Duration (HH:mm:ss)"
    MINUTES_COLUMN = "In Minutes"

    @staticmethod
    def load(
        file_path: Path,
        cohort: str
    ):
        """
        Reads the LMS export and returns attendance rows
        scoped to the given cohort, in Zoom-parser-compatible
        column shape. Company scoping happens further
        downstream via Participant_Master, the same way it
        does for every other technology.

        The export has shown up as both .xlsx and .csv across
        different months, so the reader is picked from the
        file's actual extension rather than assumed.
        """

        if file_path.suffix.lower() == ".csv":
            df = pd.read_csv(file_path)
        else:
            df = pd.read_excel(file_path)

        missing = [
            column
            for column in LMSParser.REQUIRED_COLUMNS
            if column not in df.columns
        ]

        if missing:

            raise ValueError(
                f"Missing required columns: {missing}"
            )

        if LMSParser.MINUTES_COLUMN not in df.columns:

            if LMSParser.DURATION_COLUMN not in df.columns:

                raise ValueError(
                    f"Missing required columns: "
                    f"['{LMSParser.MINUTES_COLUMN}' or "
                    f"'{LMSParser.DURATION_COLUMN}']"
                )

            total_seconds = pd.to_timedelta(
                df[LMSParser.DURATION_COLUMN].astype(str)
            ).dt.total_seconds()

            # Round half up (e.g. 2.5 -> 3), matching the Excel
            # formula this replaces - Python's round() rounds
            # half to even instead, which would silently differ.
            df[LMSParser.MINUTES_COLUMN] = (
                total_seconds / 60 + 0.5
            ).apply(math.floor)

        total_rows = len(df)

        # --------------------------------------------------
        # Scope to the current cohort
        # --------------------------------------------------

        cohort_pattern = re.compile(
            r"\bcohort\s*" + re.escape(str(cohort)) + r"\b",
            re.IGNORECASE
        )

        df = df[
            df["Batch Name"].astype(str).str.contains(
                cohort_pattern,
                na=False
            )
        ]

        matched_rows = len(df)

        # --------------------------------------------------
        # Clean and rename to Zoom-parser-compatible columns
        # --------------------------------------------------

        df = df.rename(
            columns={
                "Name": ZOOM_COLUMNS["name"],
                "Email": ZOOM_COLUMNS["email"],
                "In Minutes": ZOOM_COLUMNS["minutes"]
            }
        )

        email_column = ZOOM_COLUMNS["email"]
        minute_column = ZOOM_COLUMNS["minutes"]
        name_column = ZOOM_COLUMNS["name"]

        df[email_column] = (
            df[email_column]
            .astype(str)
            .str.strip()
            .str.lower()
        )

        df = df[df[email_column] != ""]

        df[minute_column] = pd.to_numeric(
            df[minute_column],
            errors="coerce"
        ).fillna(0)

        df[minute_column] = df[minute_column].astype(int)

        df = df[[name_column, email_column, minute_column]]

        stats = {

            "total_rows": total_rows,

            "matched_rows": matched_rows

        }

        return (

            df.reset_index(drop=True),

            stats

        )
