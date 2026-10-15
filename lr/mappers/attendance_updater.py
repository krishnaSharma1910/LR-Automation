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

        # Minutes under a matched alias are added to what the person
        # already has under their own email, never put in its place:
        # Rakshitha (June 2026 BDA) joined as herself for 85 minutes
        # and her Bosch ID registered with 0, and the old overwrite
        # left her at 0. Two aliases for one person add up the same way.
        attendance_lookup = (
            attendance_updates_df
            .assign(attendance_minutes=pd.to_numeric(
                attendance_updates_df["attendance_minutes"], errors="coerce"
            ).fillna(0))
            .groupby("email")["attendance_minutes"]
            .sum()
            .to_dict()
        )

        mapped_df = mapped_df.copy().set_index("email")

        for email, alias_minutes in attendance_lookup.items():

            if email in mapped_df.index:

                own = pd.to_numeric(
                    mapped_df.at[email, "attendance_minutes"], errors="coerce"
                )
                minutes = (0 if pd.isna(own) else own) + alias_minutes

                mapped_df.at[email, "attendance_minutes"] = minutes
                mapped_df.at[email, "attendance_status"] = (
                    "Present" if minutes > 0 else "Absent"
                )

        return mapped_df.reset_index()