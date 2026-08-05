"""
=========================================================
Learning Report Automation

Module:
    reconciliation_lookup.py

Purpose:
    Applies previously approved reconciliation mappings
    before username reconciliation.

Version:
    v1.7.0

Author:
    Krishna Sharma
=========================================================
"""

import pandas as pd


class ReconciliationLookup:
    """
    Applies known reconciliation mappings.

    Input
    -----
    review_df
    participant_df
    reconciliation_master_df

    Output
    ------
    resolved_df
    remaining_df
    """

    @staticmethod
    def apply(
        review_df: pd.DataFrame,
        participant_df: pd.DataFrame,
        reconciliation_master_df: pd.DataFrame
    ):
        """
        Applies previously approved reconciliations and
        returns attendance records in the canonical format.
        """

        review_df = review_df.copy()
        participant_df = participant_df.copy()
        reconciliation_master_df = reconciliation_master_df.copy()

        # -------------------------------------------------
        # Nothing to process
        # -------------------------------------------------

        if review_df.empty:

            return (
                pd.DataFrame(columns=["email", "attendance_minutes"]),
                review_df
            )

        # -------------------------------------------------
        # No reconciliation master available
        # -------------------------------------------------

        if reconciliation_master_df.empty:

            return (
                pd.DataFrame(),
                review_df
            )

        # -------------------------------------------------
        # Build lookup dictionaries
        # -------------------------------------------------

        reconciliation_map = dict(

            zip(

                reconciliation_master_df["zoom_email"],
                reconciliation_master_df["registered_email"]

            )

        )


        attendance_updates = []
        remaining_records = []

        # -------------------------------------------------
        # Apply reconciliation
        # -------------------------------------------------

        for _, row in review_df.iterrows():

            zoom_email = row["email"]

            if zoom_email not in reconciliation_map:

                remaining_records.append(
                    row.to_dict()
                )

                continue

            registered_email = reconciliation_map[zoom_email]
            attendance_updates.append({

                "email": registered_email,

                "attendance_minutes": row["attendance_minutes"]

            })

        attendance_updates_df = pd.DataFrame(
            attendance_updates
        )

        remaining_df = pd.DataFrame(
            remaining_records
        )

        return (
            attendance_updates_df,
            remaining_df
        )