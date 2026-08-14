"""
=========================================================
Learning Report Automation

Module:
    name_reconciliation.py

Purpose:
    Suggests possible matches for attendees who could not be
    resolved by exact email or exact-username reconciliation,
    based on similarity between the attendee's display name
    or email username and registered participants.

    Two signals are combined, taking whichever is stronger
    per candidate: name similarity and email-username
    similarity. Both are needed - Participant_Master often
    has only a first name on file, so name alone can't
    distinguish between different people who share one, but
    their registered email usually still carries the fuller
    identity (surname) that a fuzzy username comparison can
    catch even through typos.

    Unlike EmailReconciliation's exact-username tier, matches
    here are never applied automatically - both signals are
    approximate and can produce plausible-looking but wrong
    candidates. Surfaced for manual review only.

Version:
    v1.1.0

Author:
    Krishna Sharma
=========================================================
"""

import difflib

import pandas as pd

from config.participant_schema import CANONICAL_COLUMNS
from config.schema import ZOOM_COLUMNS
from lr.reconciliation.utils import split_email


MIN_CONFIDENCE = 80

MAX_CANDIDATES_PER_ATTENDEE = 3


def normalize_name(name) -> str:
    """
    Normalizes a name for similarity comparison: lowercases,
    collapses whitespace, and sorts tokens so word order
    ("Pooja Naduvinamani" vs "Naduvinamani Pooja") doesn't
    affect the match.
    """

    tokens = str(name).strip().lower().split()

    return " ".join(sorted(tokens))


def name_similarity(name_a, name_b) -> float:
    """
    Returns a 0-100 similarity score between two names.

    Participant_Master frequently has only a first name on
    file (the surname lives in the email username instead),
    so a plain character-level ratio unfairly penalizes a
    short-but-fully-correct name against a longer one. If
    every token of the shorter name appears in the longer
    one, that's scored as a strong (though not certain -
    it can't confirm the surname) match on its own; otherwise
    falls back to character-level similarity.
    """

    tokens_a = set(str(name_a).strip().lower().split())
    tokens_b = set(str(name_b).strip().lower().split())

    if tokens_a and tokens_b:

        shorter, longer = (
            (tokens_a, tokens_b)
            if len(tokens_a) <= len(tokens_b)
            else (tokens_b, tokens_a)
        )

        if shorter.issubset(longer):

            coverage = len(shorter) / len(longer)

            return 80 + 20 * coverage

    return difflib.SequenceMatcher(
        None,
        normalize_name(name_a),
        normalize_name(name_b)
    ).ratio() * 100


def username_similarity(email_a, email_b) -> float:
    """
    Returns a 0-100 similarity score between two email
    usernames (the part before @).
    """

    username_a, _ = split_email(email_a)
    username_b, _ = split_email(email_b)

    return difflib.SequenceMatcher(
        None, username_a, username_b
    ).ratio() * 100


def identity_similarity(
    zoom_name, zoom_email,
    candidate_name, candidate_email
):
    """
    Combines name similarity and email-username similarity,
    taking whichever signal is stronger. This matters because
    Participant_Master frequently only has a first name on
    file, so two different people can share the same name
    score - their registered email usernames usually still
    carry the fuller identity (surname) that disambiguates
    them. Returns (score, matched_by).
    """

    name_score = name_similarity(zoom_name, candidate_name)

    username_score = username_similarity(zoom_email, candidate_email)

    if username_score >= name_score:

        return username_score, "email"

    return name_score, "name"


class NameReconciliation:
    """
    Name-similarity based suggestion engine (suggest-only).
    """

    @staticmethod
    def reconcile(
        unresolved_df: pd.DataFrame,
        participant_df: pd.DataFrame
    ):
        """
        For each still-unresolved attendee, finds registered
        participants with a similar name and returns them as
        suggestions. Nothing is applied to attendance here.

        Returns
        -------
        suggestions_df
            One row per (attendee, candidate) pair above the
            confidence threshold, ranked by confidence.

        still_unmatched_df
            Attendees with no candidate above the threshold.
        """

        name_column = ZOOM_COLUMNS["name"]
        email_column = CANONICAL_COLUMNS["email"]
        minutes_column = "attendance_minutes"

        participant_name_column = CANONICAL_COLUMNS["name"]
        participant_email_column = CANONICAL_COLUMNS["email"]
        participant_company_column = CANONICAL_COLUMNS["company"]

        suggestion_columns = [
            "zoom_email", "zoom_name", "attendance_minutes",
            "candidate_name", "candidate_company",
            "candidate_email", "confidence", "matched_by"
        ]

        if unresolved_df.empty or name_column not in unresolved_df.columns:

            return (
                pd.DataFrame(columns=suggestion_columns),
                unresolved_df
            )

        participants = participant_df[[
            participant_name_column,
            participant_company_column,
            participant_email_column
        ]].to_dict("records")

        suggestions = []

        still_unmatched = []

        for _, row in unresolved_df.iterrows():

            zoom_name = row[name_column]

            zoom_email = row[email_column]

            candidates = []

            for participant in participants:

                confidence, matched_by = identity_similarity(
                    zoom_name,
                    zoom_email,
                    participant[participant_name_column],
                    participant[participant_email_column]
                )

                if confidence >= MIN_CONFIDENCE:

                    candidates.append((confidence, matched_by, participant))

            candidates.sort(key=lambda c: c[0], reverse=True)

            if not candidates:

                still_unmatched.append(row.to_dict())

                continue

            for confidence, matched_by, participant in (
                candidates[:MAX_CANDIDATES_PER_ATTENDEE]
            ):

                suggestions.append({

                    "zoom_email": zoom_email,

                    "zoom_name": zoom_name,

                    "attendance_minutes": row[minutes_column],

                    "candidate_name":
                        participant[participant_name_column],

                    "candidate_company":
                        participant[participant_company_column],

                    "candidate_email":
                        participant[participant_email_column],

                    "confidence": round(confidence, 1),

                    "matched_by": matched_by

                })

        suggestions_df = pd.DataFrame(
            suggestions,
            columns=suggestion_columns
        )

        still_unmatched_df = pd.DataFrame(
            still_unmatched,
            columns=unresolved_df.columns
        )

        return (

            suggestions_df,

            still_unmatched_df

        )
