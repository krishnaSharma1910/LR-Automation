"""
=========================================================
Learning Report Automation

Module:
    duplicate_handler.py

Purpose:
    Aggregates multiple Zoom attendance records for
    the same participant into a single attendance record.

Version:
    v1.3.0

Author:
    Krishna Sharma
=========================================================
"""

from typing import Dict, Tuple

import pandas as pd

from config.schema import ZOOM_COLUMNS


class DuplicateHandler:
    """
    Handles duplicate attendance entries.
    """

    @staticmethod
    def aggregate(
        attendance_df: pd.DataFrame
    ) -> Tuple[pd.DataFrame, Dict]:

        email_column = ZOOM_COLUMNS["email"]
        minutes_column = ZOOM_COLUMNS["minutes"]
        name_column = ZOOM_COLUMNS["name"]

        raw_records = len(attendance_df)

        aggregated_df = (

            attendance_df

            .groupby(email_column, as_index=False)

            .agg({

                minutes_column: "sum",

                # A participant's display name can vary slightly
                # across duplicate join records (e.g. one entry
                # via a co-host's renamed session); the first
                # occurrence is kept since it's only used for
                # downstream name-based reconciliation, not
                # identity matching.
                name_column: "first"

            })

        )

        unique_participants = len(aggregated_df)

        duplicate_records = raw_records - unique_participants

        stats = {

            "raw_records": raw_records,

            "unique_participants": unique_participants,

            "duplicate_records": duplicate_records

        }

        return aggregated_df, stats