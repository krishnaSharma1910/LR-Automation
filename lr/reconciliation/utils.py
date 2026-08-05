"""
=========================================================
Learning Report Automation

Module:
    utils.py

Purpose:
    Utility functions for the reconciliation engine.

Version:
    v1.5.3.2

Author:
    Krishna Sharma
=========================================================
"""

from typing import Dict, List, Tuple

import pandas as pd

from config.participant_schema import CANONICAL_COLUMNS


def split_email(email: str) -> Tuple[str, str]:
    """
    Split an email into username and domain.

    Example
    -------
    john.doe@company.com

    Returns
    -------
    ("john.doe", "company.com")
    """

    email = str(email).strip().lower()

    if "@" not in email:
        return "", ""

    return tuple(email.split("@", 1))


def build_username_lookup(
    participant_df: pd.DataFrame
) -> Dict[str, List[dict]]:
    """
    Build a username lookup dictionary.

    Structure
    ---------

    {
        "john.doe":
        [
            {
                "participant_name": "...",
                "company": "...",
                "email": "...",
                "domain": "..."
            }
        ]
    }
    """

    lookup = {}

    email_col = CANONICAL_COLUMNS["email"]

    for _, row in participant_df.iterrows():

        username, domain = split_email(row[email_col])

        participant = {

            "participant_name": row["participant_name"],

            "company": row["company"],

            "email": row[email_col],

            "domain": domain

        }

        lookup.setdefault(username, []).append(participant)

    return lookup