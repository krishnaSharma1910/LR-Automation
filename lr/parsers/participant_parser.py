"""
=========================================================
Learning Report Automation

Module:
    participant_parser.py

Purpose:
    Reads and standardizes participant master files.

Version:
    v1.5.1
=========================================================
"""

import pandas as pd

from config.participant_schema import (
    CANONICAL_COLUMNS,
    SOURCE_COLUMN_MAPPING
)


class ParticipantParser:

    @staticmethod
    def load(file_path):

        df = pd.read_excel(file_path)

        # ---------------------------------------------
        # Remove unnamed columns
        # ---------------------------------------------

        df = df.loc[
            :,
            ~df.columns.astype(str).str.startswith("Unnamed")
        ]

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

        df = df[required].copy()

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