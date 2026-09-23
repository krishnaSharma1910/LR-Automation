"""
=========================================================
Learning Report Automation

Module:
    lr/deep_mentoring/matcher.py

Purpose:
    Matches one Zoom export against one Deep Mentoring group's
    roster members for one session. Implements the matching
    rules from the Phase 1 brief:

    - Skip the host (Guest = "No") and any
      @nasscomfoundation.org address entirely - never even
      reviewed.
    - Match against the CHOSEN group's members only, never the
      whole roster.
    - A linked member's IDENTITY, not just its roster email,
      drives matching: roster_linker.py may have resolved a
      roster row to a Postgres participant under a DIFFERENT
      email (the roster is self-reported form data and is
      sometimes wrong - see roster_linker.py's module docstring
      for the concrete cases this fixes). A Zoom attendee matches
      a member if their email equals EITHER the roster email or
      the linked participant's email, normalized; likewise a
      member's name-match set includes both names. Without this,
      someone who attends Zoom with their real registered email
      would be missed while an unrelated "unknown attendee" shows
      up instead - wrong in both directions.
    - Email first (exact, normalized, against either identity
      email). Falls back to name only when there's no email
      match.
    - Auto-match by name only when the token sets are exactly
      equal (order/case-insensitive), against either identity
      name - anything weaker goes to Review with scored
      candidates, using name_similarity from
      lr/reconciliation/name_reconciliation.py (reused
      directly, not through NameReconciliation.reconcile() -
      that class floors candidates at MIN_CONFIDENCE=80 and
      Phase 1 explicitly wants sub-threshold candidates shown,
      just clearly scored).
    - Dedupe after matching, per participant: two rows for the
      same person (however named or addressed) count once,
      minutes summed, keyed by the member's own roster email
      (the stable identifier used throughout the workbook).

    Also produces two kinds of warnings: a group-inference
    disagreement (an attendee who Postgres-independently
    resolves, by email or exact name, to a DIFFERENT roster
    group than the one this file was assigned to) and a
    filename/technology cross-check (D1: filenames are never
    used to CHOOSE a group, only as a soft sanity warning).

Version:
    v1.0.0

Author:
    Krishna Sharma
=========================================================
"""

import re
from dataclasses import dataclass, field

import pandas as pd

from lr.deep_mentoring.constants import (
    DM_ZOOM_COLUMNS,
    SKIP_EMAIL_DOMAIN,
    TECHNOLOGY_FILENAME_ALIASES,
)
from lr.deep_mentoring.roster import (
    normalize_email,
    normalized_token_set,
    strip_trailing_parenthetical,
)
from lr.reconciliation.name_reconciliation import name_similarity

MAX_REVIEW_CANDIDATES = 3


@dataclass
class MatchOutcome:

    present_minutes: dict = field(default_factory=dict)  # roster email -> minutes
    review_rows: list = field(default_factory=list)
    warnings: list = field(default_factory=list)


def _group_technology_code(group_code: str) -> str:
    """"DM-AI-15 (B2)" -> "AI". Falls back to "" if the code
    doesn't match the expected DM-<CODE>-<NUM> shape."""

    match = re.match(r"^DM-([A-Za-z]+)-", group_code)

    return match.group(1).upper() if match else ""


def filename_mismatch_warning(group_code: str, source_filename: str) -> dict | None:
    """D1: soft cross-check only, never used to choose the group."""

    technology_code = _group_technology_code(group_code)

    aliases = TECHNOLOGY_FILENAME_ALIASES.get(technology_code, [])

    lowered_filename = source_filename.lower()

    for alias in aliases:

        if len(alias) > 3:

            if alias in lowered_filename:
                return None

        elif re.search(rf"\b{re.escape(alias)}\b", lowered_filename):

            return None

    return {
        "type": "filename_mismatch",
        "group": group_code,
        "detail": (
            f"File '{source_filename}' doesn't obviously name "
            f"technology '{technology_code}' (group {group_code}'s "
            "technology) - confirm the right file was assigned to "
            "this group."
        ),
    }


def _identity_indexes(rows: list) -> tuple:
    """
    Builds email/name lookups covering EACH row's full identity -
    its own roster email/name plus, when roster_linker.py linked
    it, the participant's email/name too. Shared by group_members
    and full_roster so both the match itself and the
    group-inference warning see the same widened identity.
    """

    by_email = {}
    by_token_set = {}

    for row in rows:

        emails = {row["email"], row.get("linked_email") or ""}
        names = {row["name"], row.get("linked_name") or row["name"]}

        for email in emails:

            if email:
                by_email[email] = row

        for name in names:

            tokens = normalized_token_set(name)

            by_token_set.setdefault(tokens, []).append(row)

    # A row whose two names produced the SAME token set must only
    # appear once per token set (common case: unlinked, or linked
    # to itself) - de-duplicate without disturbing row order.
    for tokens, rows_for_tokens in by_token_set.items():

        seen_ids = set()
        deduped = []

        for row in rows_for_tokens:

            row_id = id(row)

            if row_id not in seen_ids:
                seen_ids.add(row_id)
                deduped.append(row)

        by_token_set[tokens] = deduped

    return by_email, by_token_set


def _best_name_score(stripped_name: str, member: dict) -> float:
    """Scores against both the roster name and, when linked, the
    participant's name - same identity-widening as _identity_indexes,
    so a review candidate's score reflects whichever name is the
    better match."""

    score = name_similarity(stripped_name, member["name"])

    linked_name = member.get("linked_name")

    if linked_name:
        score = max(score, name_similarity(stripped_name, linked_name))

    return score


def _top_candidates(stripped_name: str, group_members: list) -> list:

    scored = sorted(
        (
            (_best_name_score(stripped_name, member), member)
            for member in group_members
        ),
        key=lambda pair: pair[0],
        reverse=True,
    )

    return [
        {
            "candidate_name": member["name"],
            "candidate_email": member["email"],
            "score": round(score, 1),
        }
        for score, member in scored[:MAX_REVIEW_CANDIDATES]
    ]


def match_zoom_file(
    zoom_df: pd.DataFrame,
    group_code: str,
    session_number: int,
    group_members: list,
    full_roster: list,
    resolutions: dict,
    source_filename: str,
) -> MatchOutcome:
    """
    group_members: roster rows (see roster.load_roster) whose
    group == group_code.

    full_roster: every roster row, all groups - used only for
    the group-inference warning, never for matching itself.

    resolutions: {(group, session, raw_name, raw_email):
    "reject" | assign_email} - see cli.py for how
    resolutions.csv is loaded into this shape.
    """

    outcome = MatchOutcome()

    mismatch_warning = filename_mismatch_warning(group_code, source_filename)

    if mismatch_warning is not None:
        outcome.warnings.append(mismatch_warning)

    members_by_email, members_by_token_set = _identity_indexes(group_members)

    full_roster_by_email, full_roster_by_token_set = _identity_indexes(full_roster)

    name_column = DM_ZOOM_COLUMNS["name"]
    email_column = DM_ZOOM_COLUMNS["email"]
    minutes_column = DM_ZOOM_COLUMNS["minutes"]
    guest_column = DM_ZOOM_COLUMNS["guest"]

    for _, row in zoom_df.iterrows():

        guest = str(row[guest_column]).strip().lower()
        email = normalize_email(row[email_column])
        raw_name = str(row[name_column]).strip()
        minutes = int(row[minutes_column])

        # D4: skipped entirely, never reviewed.
        if guest == "no":
            continue

        if email and email.endswith("@" + SKIP_EMAIL_DOMAIN):
            continue

        stripped_name = strip_trailing_parenthetical(raw_name)
        token_set = normalized_token_set(stripped_name)

        matched_member = None

        if email and email in members_by_email:

            matched_member = members_by_email[email]

        else:

            name_matches = members_by_token_set.get(token_set, [])

            if len(name_matches) == 1:
                matched_member = name_matches[0]

        if matched_member is not None:

            outcome.present_minutes[matched_member["email"]] = (
                outcome.present_minutes.get(matched_member["email"], 0) + minutes
            )

            continue

        # --- group-inference warning: does this attendee
        # actually belong to a different group entirely? ---

        inferred_row = None

        if email and email in full_roster_by_email:

            inferred_row = full_roster_by_email[email]

        else:

            full_matches = full_roster_by_token_set.get(token_set, [])

            if len(full_matches) == 1:
                inferred_row = full_matches[0]

        if inferred_row is not None and inferred_row["group"] != group_code:

            outcome.warnings.append({
                "type": "group_inference_disagreement",
                "group": group_code,
                "detail": (
                    f"Attendee '{raw_name}' ({email or 'no email'}) "
                    f"appears to belong to group "
                    f"'{inferred_row['group']}', not the assigned "
                    f"group '{group_code}'."
                ),
            })

        outcome.review_rows.append({
            "group": group_code,
            "session": session_number,
            "raw_name": raw_name,
            "raw_email": email,
            "minutes": minutes,
            "candidates": _top_candidates(stripped_name, group_members),
        })

    # --- apply resolutions.csv, if any of these rows were
    # already confirmed by Krishna ---

    still_unresolved = []

    for review_row in outcome.review_rows:

        key = (
            group_code, session_number,
            review_row["raw_name"], review_row["raw_email"],
        )

        resolution = resolutions.get(key)

        if resolution is None:

            still_unresolved.append(review_row)

            continue

        if resolution == "reject":
            continue

        assign_email = normalize_email(resolution)

        if assign_email in members_by_email:

            outcome.present_minutes[assign_email] = (
                outcome.present_minutes.get(assign_email, 0)
                + review_row["minutes"]
            )

        else:

            review_row["candidates"] = review_row["candidates"] + [{
                "candidate_name": "",
                "candidate_email": "",
                "score": None,
            }]

            review_row["resolution_error"] = (
                f"resolutions.csv assigned '{resolution}', which is "
                f"not a member of {group_code} - left unresolved."
            )

            still_unresolved.append(review_row)

    outcome.review_rows = still_unresolved

    return outcome
