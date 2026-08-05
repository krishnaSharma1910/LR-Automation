"""
=========================================================
Learning Report Automation

Module:
    attendance_processor.py

Purpose:
    Applies attendance rules based on technology.

Version:
    v1.4.0

Author:
    Krishna Sharma
=========================================================
"""

import pandas as pd

from config.schema import ZOOM_COLUMNS
from config.rules import ATTENDANCE_RULES


class AttendanceProcessor:

    @staticmethod
    def apply_rules(
        attendance_df: pd.DataFrame,
        technology: str
    ) -> pd.DataFrame:

        attendance_df = attendance_df.copy()

        minute_column = ZOOM_COLUMNS["minutes"]

        # Get the rule for the detected technology
        rule = ATTENDANCE_RULES.get(technology, {})

        limit = rule.get("max_minutes")

        if limit is not None:

            attendance_df[minute_column] = attendance_df[
                minute_column
            ].clip(upper=limit)

        return attendance_df