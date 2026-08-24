"""
=========================================================
Learning Report Automation

Module:
    reconciliation_parser.py

Purpose:
    Reads the Reconciliation Master and validates its
    structure.

Version:
    v1.6.0

Author:
    Krishna Sharma
=========================================================
"""

from pathlib import Path

import pandas as pd


class ReconciliationParser:
    """
    Parser for the Reconciliation Master.

    Expected Columns
    ----------------
    zoom_email
    registered_email
    """

    REQUIRED_COLUMNS = [

        "zoom_email",
        "registered_email"

    ]

    @staticmethod
    def load(file_path: Path) -> pd.DataFrame:
        """
        Loads the reconciliation master.

        Returns an empty DataFrame if the file
        contains no mappings.
        """

        path = Path(file_path)

        if not path.exists():
            raise FileNotFoundError(
                f"Reconciliation master not found: {path}"
            )

        if path.stat().st_size == 0:
            return pd.DataFrame(
                columns=ReconciliationParser.REQUIRED_COLUMNS
            )

        reconciliation_df = pd.read_excel(file_path)

        reconciliation_df.columns = (

            reconciliation_df.columns
            .str.strip()
            .str.lower()

        )

        for column in ReconciliationParser.REQUIRED_COLUMNS:

            if column not in reconciliation_df.columns:

                raise ValueError(

                    f"Missing required column: {column}"

                )

        reconciliation_df = reconciliation_df[
            ReconciliationParser.REQUIRED_COLUMNS
        ]

        reconciliation_df = reconciliation_df.dropna(
            how="all"
        )

        reconciliation_df = reconciliation_df.fillna("")

        for column in ReconciliationParser.REQUIRED_COLUMNS:

            reconciliation_df[column] = (
                reconciliation_df[column]
                .astype(str)
                .str.strip()
                .str.lower()
            )

        reconciliation_df = reconciliation_df.drop_duplicates(
            subset=["zoom_email"],
            keep="last"
        ).reset_index(drop=True)

        return reconciliation_df