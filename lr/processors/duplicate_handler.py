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

        raw_records = len(attendance_df)

        aggregated_df = (

            attendance_df

            .groupby(email_column, as_index=False)

            .agg({

                minutes_column: "sum"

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