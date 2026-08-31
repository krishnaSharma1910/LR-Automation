"""
=========================================================
Learning Report Automation

Module:
    participant_parser.py

Purpose:
    Reads and standardizes participant master files.

    The export has shown up as both .xlsx and .csv across
    different periods, so the reader is picked from the
    file's actual extension rather than assumed (same
    approach as LMSParser). CSV exports saved from Excel on
    Windows are typically cp1252, not UTF-8, so a plain
    utf-8 read is tried first and cp1252 is the fallback.

    Some participants are tagged SPOC (a company point of
    contact, not a trainee) in an extra column that has no
    header of its own - the flag is detected by its "SPOC"
    value rather than assumed to sit in a fixed column
    position, since that position has already shifted once.

Version:
    v1.6.0
=========================================================
"""

from pathlib import Path

import pandas as pd

from config.participant_schema import (
    CANONICAL_COLUMNS,
    SOURCE_COLUMN_MAPPING
)


class ParticipantParser:

    @staticmethod
    def load(file_path):

        file_path = Path(file_path)

        if file_path.suffix.lower() == ".csv":

            try:
                df = pd.read_csv(file_path, encoding="utf-8-sig")
            except UnicodeDecodeError:
                df = pd.read_csv(file_path, encoding="cp1252")

        else:

            df = pd.read_excel(file_path)

        # ---------------------------------------------
        # Detect the SPOC flag column before it's
        # dropped as an unnamed column
        # ---------------------------------------------

        is_spoc = pd.Series(False, index=df.index)

        for column in df.columns:

            if not str(column).startswith("Unnamed"):
                continue

            flagged = (
                df[column].astype(str).str.strip().str.upper() == "SPOC"
            )

            is_spoc = is_spoc | flagged

        # ---------------------------------------------
        # Remove unnamed columns
        # ---------------------------------------------

        df = df.loc[
            :,
            ~df.columns.astype(str).str.startswith("Unnamed")
        ]

        df["is_spoc"] = is_spoc.values

        # ---------------------------------------------
        # Rename source columns
        # ---------------------------------------------

        df = df.rename(columns=SOURCE_COLUMN_MAPPING)

        required = list(CANONICAL_COLUMNS.values())

        missing = [
            column
            for column in required
            if column not in df.columns
        ]

        if missing:

            raise ValueError(
                f"Missing required columns: {missing}"
            )

        # ---------------------------------------------
        # Keep only required columns
        # ---------------------------------------------

        df = df[required + ["is_spoc"]].copy()

        # ---------------------------------------------
        # Remove empty rows
        # ---------------------------------------------

        df = df.dropna(
            subset=[
                CANONICAL_COLUMNS["name"],
                CANONICAL_COLUMNS["email"]
            ],
            how="all"
        )

        # ---------------------------------------------
        # Normalize values
        # ---------------------------------------------

        df[CANONICAL_COLUMNS["email"]] = (
            df[CANONICAL_COLUMNS["email"]]
            .astype(str)
            .str.strip()
            .str.lower()
        )

        df[CANONICAL_COLUMNS["name"]] = (
            df[CANONICAL_COLUMNS["name"]]
            .astype(str)
            .str.strip()
        )

        df[CANONICAL_COLUMNS["company"]] = (
            df[CANONICAL_COLUMNS["company"]]
            .fillna("")
            .astype(str)
            .str.strip()
        )

        # Nullable - a SPOC row has no phase in the source file. Not
        # normalized to a guaranteed None here: pandas re-coerces an
        # assigned None straight back to a float NaN on a column
        # like this one (observed directly, not merely a
        # theoretical edge case), so a missing phase can reach the
        # caller as float('nan') regardless of what's done in this
        # function. sync_participants() is the one that must treat
        # "any non-string value" as "no phase on this row" - see
        # its own _clean_phase().

        before = len(df)

        df = df.drop_duplicates(
            subset=[CANONICAL_COLUMNS["email"]],
            keep="first"
        )

        stats = {

            "total_records": before,

            "unique_participants": len(df),

            "duplicates_removed": before - len(df)

        }

        return (
            df.reset_index(drop=True),
            stats
        )