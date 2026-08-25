"""
=========================================================
Learning Report Automation

Module:
    email_reconciliation.py

Purpose:
    Reconciles unmatched attendance records against the
    participant master using username-based matching.

Version:
    v1.5.4

Author:
    Krishna Sharma
=========================================================
"""

import pandas as pd

from config.participant_schema import CANONICAL_COLUMNS

from lr.reconciliation.utils import (
    split_email,
    build_username_lookup
)


class EmailReconciliation:
    """
    Username based reconciliation engine.

    Current Logic
    -------------
    1. Split emails into username/domain
    2. Build username lookup
    3. Compare unmatched usernames
    4. Generate reconciliation suggestions

    A suggestion is only produced when a username resolves to
    exactly one registered participant. If the same username
    belongs to more than one participant (e.g. after the
    master grows to include a name collision across two
    companies), the match is ambiguous and is left unresolved
    for manual review instead of being guessed at.
    """

    @staticmethod
    def reconcile(
        unmatched_df: pd.DataFrame,
        participant_df: pd.DataFrame
    ):

        reconciliation_df = unmatched_df.copy()
        participant_lookup_df = participant_df.copy()

        email_column = CANONICAL_COLUMNS["email"]

        suggestion_columns = [
            "zoom_email", "zoom_domain", "attendance_minutes",
            "participant_name", "company", "registered_email",
            "registered_domain", "reason", "confidence"
        ]

        # -------------------------------------------------
        # Nothing to reconcile
        # -------------------------------------------------
        #
        # (e.g. every attendee matched directly, or was
        # resolved by an earlier stage already - in which case
        # reconciliation_df is an empty frame with NO columns
        # at all, not just no rows: an upstream stage builds it
        # via pd.DataFrame(list_of_dicts), and pandas gives a
        # columnless frame when that list is empty). Must be
        # checked before the column-validation below, or a
        # legitimate "nothing left to do" gets misreported as a
        # missing-column error. Also short-circuits before
        # running username-splitting on an empty frame, which
        # pandas can't shape back into columns.

        if reconciliation_df.empty:

            return (
                pd.DataFrame(columns=suggestion_columns),
                reconciliation_df,
                {
                    "total_unmatched": 0,
                    "suggestions_found": 0,
                    "still_unmatched": 0
                }
            )

        # -------------------------------------------------
        # Validate Columns
        # -------------------------------------------------

        if email_column not in reconciliation_df.columns:
            raise ValueError(
                f"Missing required column: {email_column}"
            )

        if email_column not in participant_lookup_df.columns:
            raise ValueError(
                f"Missing required column: {email_column}"
            )

        # -------------------------------------------------
        # Split Emails
        # -------------------------------------------------

        reconciliation_df[
            ["username", "domain"]
        ] = reconciliation_df[email_column].apply(
            lambda x: pd.Series(split_email(x))
        )

        participant_lookup_df[
            ["username", "domain"]
        ] = participant_lookup_df[email_column].apply(
            lambda x: pd.Series(split_email(x))
        )

        # -------------------------------------------------
        # Username Lookup
        # -------------------------------------------------

        participant_lookup = build_username_lookup(
            participant_lookup_df
        )

        # -------------------------------------------------
        # Reconciliation
        # -------------------------------------------------

        suggestions = []

        unresolved = []

        for _, row in reconciliation_df.iterrows():

            username = row["username"]

            candidates = participant_lookup.get(username, [])

            if len(candidates) == 1:

                participant = candidates[0]

                suggestions.append({

                    "zoom_email":
                        row[email_column],

                    "zoom_domain":
                        row["domain"],

                    "attendance_minutes":
                        row["attendance_minutes"],

                    "participant_name":
                        participant["participant_name"],

                    "company":
                        participant["company"],

                    "registered_email":
                        participant["email"],

                    "registered_domain":
                        participant["domain"],

                    "reason":
                        "Username Match",

                    "confidence":
                        100

                })

            else:

                unresolved.append(row.to_dict())

        # -------------------------------------------------
        # Output DataFrames
        # -------------------------------------------------
        #
        # Columns are pinned explicitly so an empty result
        # (e.g. every attendee matched directly, nothing left
        # to reconcile) still has the columns downstream code
        # expects, instead of an empty frame with none at all.

        suggestions_df = pd.DataFrame(suggestions, columns=suggestion_columns)

        unresolved_df = pd.DataFrame(unresolved, columns=reconciliation_df.columns)

        # -------------------------------------------------
        # Statistics
        # -------------------------------------------------

        stats = {

            "total_unmatched":
                len(reconciliation_df),

            "suggestions_found":
                len(suggestions_df),

            "still_unmatched":
                len(unresolved_df)

        }

        return (

            suggestions_df,

            unresolved_df,

            stats

        )