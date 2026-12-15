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
# Foundation staff
# ---------------------------------------------------------
#
# Staff who join a session (organisers, observers) are not
# participants. They are left out of attendance - counted in the
# run's summary, never written to the review queue. Applied only
# to attendees no registered participant matched, so a registered
# participant is never left out by it.
#
# Teams knows whether an attendee is from the Foundation's own
# Microsoft 365 tenant, and uses that first, with this domain as
# the fallback. Zoom has only the address.

STAFF_EMAIL_DOMAIN = "nasscomfoundation.org"

# On for Zoom uploads since 2026-12-15, after production's counts were
# checked: 1 active participant on the domain (matched first, so never
# left out), 0 approved matches and 0 saved mappings from it. Teams
# always applies it. False switches Zoom back to queueing these
# addresses for review.
STAFF_DOMAIN_RULE_FOR_ZOOM = True

STAFF_REASON = "Foundation staff"
TRAINER_REASON = "Session trainer"


def is_staff_email(email) -> bool:
    """True for an @nasscomfoundation.org address."""

    _, domain = split_email(str(email or "").strip().lower())

    return domain == STAFF_EMAIL_DOMAIN


def staff_by_domain(emails) -> dict:
    """{email: STAFF_REASON} for every Foundation address in emails -
    the shape run_reconciliation_and_report()'s excluded_attendees
    takes."""

    return {
        str(email).strip().lower(): STAFF_REASON
        for email in emails
        if is_staff_email(email)
    }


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