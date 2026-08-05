"""
=========================================================
Learning Report Automation

Module:
    attendance_mapper.py

Purpose:
    Maps processed Zoom attendance to the participant
    master using participant email.

Version:
    v1.5.2

Author:
    Krishna Sharma
=========================================================
"""

import pandas as pd

from config.participant_schema import CANONICAL_COLUMNS
from config.schema import ZOOM_COLUMNS


class AttendanceMapper:

    @staticmethod
    def map(
        participant_df: pd.DataFrame,
        attendance_df: pd.DataFrame
    ):

        participant_df = participant_df.copy()
        attendance_df = attendance_df.copy()

        # ---------------------------------------------
        # Rename attendance columns to canonical names
        # ---------------------------------------------

        attendance_df = attendance_df.rename(
            columns={
                ZOOM_COLUMNS["email"]: CANONICAL_COLUMNS["email"],
                ZOOM_COLUMNS["minutes"]: "attendance_minutes"
            }
        )

        # ---------------------------------------------
        # Merge participant master with attendance
        # ---------------------------------------------

        mapped_df = participant_df.merge(
            attendance_df,
            how="left",
            on=CANONICAL_COLUMNS["email"]
        )

        # ---------------------------------------------
        # Missing attendance = 0
        # ---------------------------------------------

        mapped_df["attendance_minutes"] = (
            mapped_df["attendance_minutes"]
            .fillna(0)
            .astype(int)
        )

        # ---------------------------------------------
        # Attendance Status
        # ---------------------------------------------

        mapped_df["attendance_status"] = mapped_df[
            "attendance_minutes"
        ].apply(
            lambda x: "Present" if x > 0 else "Absent"
        )

        # ---------------------------------------------
        # Find unmatched attendees
        # ---------------------------------------------

        unmatched_df = attendance_df[
            ~attendance_df[
                CANONICAL_COLUMNS["email"]
            ].isin(
                participant_df[
                    CANONICAL_COLUMNS["email"]
                ]
            )
        ].copy()

        # ---------------------------------------------
        # Statistics
        # ---------------------------------------------

        stats = {

            "registered_participants": len(participant_df),

            "matched_participants": (
                mapped_df["attendance_status"] == "Present"
            ).sum(),

            "absent_participants": (
                mapped_df["attendance_status"] == "Absent"
            ).sum(),

            "unregistered_attendees": len(unmatched_df)

        }

        return mapped_df, unmatched_df, stats