"""
=========================================================
Learning Report Automation

Module:
    attendance_rules.py

Purpose:
    Business rules used during attendance validation
    and unmatched attendee classification.

Version:
    v1.6.0

Author:
    Krishna Sharma
=========================================================
"""
import pandas as pd

from lr.reconciliation.utils import split_email


# ---------------------------------------------------------
# Public Email Domains
# ---------------------------------------------------------

PUBLIC_EMAIL_DOMAINS = {

    "gmail.com",
    "yahoo.com",
    "hotmail.com",
    "outlook.com",
    "live.com"

}


# ---------------------------------------------------------
# Bosch Legacy Alias Suffixes
# ---------------------------------------------------------

BOSCH_LEGACY_SUFFIXES = (

    "cob",
    "kor",
    "ban",
    "hyd",
    "pu",
    "bmh"

)


# ---------------------------------------------------------
# Helper Functions
# ---------------------------------------------------------

def is_public_email(domain: str) -> bool:
    """
    Returns True if the email belongs
    to a public email provider.
    """

    return domain.lower() in PUBLIC_EMAIL_DOMAINS


def is_bosch_legacy_alias(username: str) -> bool:
    """
    Identifies Bosch legacy alias usernames.

    Examples
    --------
    hbw1cob
    pta7kor
    jak1hyd

    Genuine Bosch IDs such as:

        kajal.bangera
        bhavna.dubey

    are NOT treated as aliases.
    """

    username = username.lower().strip()

    if "." in username:
        return False

    if len(username) > 10:
        return False

    return username.endswith(BOSCH_LEGACY_SUFFIXES)


def classify_unmatched(email: str):
    """
    Classifies an unmatched attendee.

    Returns
    -------
    tuple

    (
        classification,
        reason
    )
    """

    username, domain = split_email(email)

    # Not ignored: these are real Bosch employees joining with their
    # ID-style address (iff3kor@bosch.com for N Nisha). Ignoring them
    # lost June-August 2026 attendance for dozens of people. Once a
    # match is approved, the saved mapping resolves them before this.
    if is_bosch_legacy_alias(username):

        return (

            "Needs Review",
            "Bosch ID email"

        )

    if is_public_email(domain):

        return (

            "Needs Review",
            "Personal Email"

        )

    return (

        "Needs Review",
        "Unknown Corporate Email"

    )


def classify_unmatched_attendees(
    unmatched_df: pd.DataFrame
):
    """
    Classifies every unmatched attendee.

    Returns
    -------
    ignored_df
        Records that should not be reconciled.

    review_df
        Records that require further processing.
    """

    classified_df = unmatched_df.copy()

    classified_df["classification"] = pd.Series(dtype=object)
    classified_df["reason"] = pd.Series(dtype=object)

    if not classified_df.empty:

        classifications = classified_df["email"].apply(
            classify_unmatched
        )

        classified_df[
            ["classification", "reason"]
        ] = pd.DataFrame(
            classifications.tolist(),
            index=classified_df.index
        )

    ignored_df = classified_df[
        classified_df["classification"] == "Ignored"
    ].reset_index(drop=True)

    review_df = classified_df[
        classified_df["classification"] == "Needs Review"
    ].reset_index(drop=True)

    return ignored_df, review_df