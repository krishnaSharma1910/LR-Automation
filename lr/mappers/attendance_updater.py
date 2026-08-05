"""
=========================================================
Learning Report Automation

Module:
    attendance_updater.py

Purpose:
    Updates the canonical attendance register using
    previously reconciled attendance records.

Version:
    v1.8.0

Author:
    Krishna Sharma
=========================================================
"""

import pandas as pd


class AttendanceUpdater:
    """
    Updates attendance for previously reconciled participants.
    """

    @staticmethod
    def update(
        mapped_df: pd.DataFrame,
        attendance_updates_df: pd.DataFrame
    ) -> pd.DataFrame:

        mapped_df = mapped_df.copy()
        attendance_updates_df = attendance_updates_df.copy()

        # Nothing to update
        if attendance_updates_df.empty:
            return mapped_df

        # Build lookup
        attendance_lookup = dict(

            zip(

                attendance_updates_df["email"],
                attendance_updates_df["attendance_minutes"]

            )

        )
        mapped_df = mapped_df.copy().set_index("email")
        
        for email, minutes in attendance_lookup.items():

            if email in mapped_df.index:

                mapped_df.at[email, "attendance_minutes"] = minutes
                mapped_df.at[email, "attendance_status"] = (
                    "Present" if minutes > 0 else "Absent"
                )

        return mapped_df.reset_index()
        # Update attendance
        for index, row in mapped_df.iterrows():

            email = row["email"]

            if email in attendance_lookup:

                minutes = attendance_lookup[email]

                mapped_df.at[index, "attendance_minutes"] = minutes

                mapped_df.at[index, "attendance_status"] = (
                    "Present"
                    if minutes > 0
                    else "Absent"
                )

        return mapped_df