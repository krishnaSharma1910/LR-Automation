"""
=========================================================
Learning Report Automation

Module:
    lr/deep_mentoring/db_import.py

Purpose:
    Deep Mentoring Phase 2's write path: turns roster_linker.py's
    output (one RosterLink per roster row, already resolved
    against ACTIVE participants and roster_overrides.csv) into
    real groups/group_members rows, a deep_mentoring_roster_links
    row per linked member (the roster-side identity - roster_email/
    roster_name/link_method/link_score - attendance_import.py reads
    instead of ever touching the roster workbook at request time),
    and any unresolved roster row into a deep_mentoring_review_queue
    row (kind="roster_link"). This is the only place in Deep
    Mentoring that writes to the database - lr/deep_mentoring/cli.py
    (Phase 1) stays read-only and keeps working unchanged as the
    fallback (see DEEP_MENTORING.md).

    Run as a deliberate, out-of-band step (python -m
    lr.deep_mentoring.import_roster, from Krishna's own machine) -
    never from a web request. Roster linking is resolved here, once,
    at import time; attendance capture later reads what this wrote,
    never recomputes it (see DEEP_MENTORING.md).

    Idempotent by design: safe to re-run against the same roster.
    A group is upserted by (external_system="deep_mentoring",
    external_ref=<roster group code, e.g. "DM-AI-15">) - already
    a globally unique, stable identifier, since every group code
    is technology-prefixed. A membership is only inserted if that
    (group, participant) pair doesn't already exist. A
    roster-link review row is only inserted if no unresolved one
    already exists for that exact (group, raw_email) pair.

    Existing links are never recomputed by a stricter rule: a row
    that roster_linker.py now sends to review ONLY because its
    exact-email match fails the surname check
    (SURNAME_MISMATCH_CODE), but that an earlier import already
    linked in the same group under the same roster email, keeps
    that link untouched and raises no review row
    (existing_links_kept). The surname check applies to new links.

    A row that was unlinked on an earlier run and is now linked
    (Krishna added a roster_overrides.csv entry, most commonly)
    gets its open review row RESOLVED - resolved_at/resolved_by/
    resolution set, provenance naming what it was linked to and
    how - never left open and never silently deleted. See
    _resolve_open_reviews().

    Batches its reads (existing groups/members/open-review-rows
    are each loaded once, up front, keyed by what the roster
    already tells us) rather than one query per roster row - this
    runs against a remote Neon branch, not localhost, and 271
    roster rows at one round trip each was the difference between
    seconds and minutes.

    Never touches participants.company_id, never creates a
    participant (an unlinked row gets a review row, never a
    participant - same as Phase 1's workbook), and never writes
    anything under attendance_records/reporting_cycles/
    unmatched_attendees - those stay the monthly Zoom/WWRT
    pipeline's alone.

Version:
    v1.1.0

Author:
    Krishna Sharma
=========================================================
"""

from sqlalchemy import select
from sqlalchemy.orm import Session

from lr.core.option_sets import EXTERNAL_SYSTEM_DEEP_MENTORING
from lr.deep_mentoring.roster_linker import SURNAME_MISMATCH_CODE
from lr.db.models import (
    DeepMentoringReviewQueue,
    DeepMentoringRosterLink,
    Group,
    GroupMember,
    utcnow,
)

MENTORING_GROUP_TYPE = 100000001  # GROUP_TYPES[100000001] == "Mentoring Group"


def _group_name(group_code: str, technology: str) -> str:

    return f"Deep Mentoring - {technology} - {group_code}"


def _load_or_create_groups(db: Session, links: list) -> tuple:
    """
    One SELECT for every group these links reference, then one
    INSERT+flush for whatever's missing. Returns (groups_by_code,
    created_codes) - groups_by_code covers every code in links,
    whether it already existed or was just created; created_codes
    is the subset this call actually inserted.
    """

    group_codes = {link.roster_row["group"] for link in links}

    existing = db.execute(
        select(Group).where(
            Group.external_system == EXTERNAL_SYSTEM_DEEP_MENTORING,
            Group.external_ref.in_(group_codes),
        )
    ).scalars().all()

    groups_by_code = {group.external_ref: group for group in existing}

    new_codes = group_codes - groups_by_code.keys()

    # First technology seen per new code, for naming - a group code
    # is technology-prefixed already (e.g. "DM-AI-15"), so every
    # roster row sharing a code shares a technology too.
    technology_by_code = {}
    for link in links:
        code = link.roster_row["group"]
        if code in new_codes and code not in technology_by_code:
            technology_by_code[code] = link.roster_row["technology"]

    for code in sorted(new_codes):

        group = Group(
            name=_group_name(code, technology_by_code[code]),
            type=MENTORING_GROUP_TYPE,
            external_system=EXTERNAL_SYSTEM_DEEP_MENTORING,
            external_ref=code,
        )
        db.add(group)
        groups_by_code[code] = group

    if new_codes:
        db.flush()  # populate .id on the newly-created Group rows

    return groups_by_code, new_codes


def _load_existing_member_pairs(db: Session, group_ids: list) -> set:

    if not group_ids:
        return set()

    rows = db.execute(
        select(GroupMember.group_id, GroupMember.participant_id).where(
            GroupMember.group_id.in_(group_ids)
        )
    ).all()

    return {(group_id, participant_id) for group_id, participant_id in rows}


def _load_existing_roster_links(db: Session, group_ids: list) -> dict:
    """{(group_id, participant_id): DeepMentoringRosterLink} for
    every roster link already on these groups."""

    if not group_ids:
        return {}

    rows = db.execute(
        select(DeepMentoringRosterLink).where(
            DeepMentoringRosterLink.group_id.in_(group_ids)
        )
    ).scalars().all()

    return {(row.group_id, row.participant_id): row for row in rows}


def _load_open_reviews_by_key(db: Session, group_ids: list) -> dict:
    """{(group_id, raw_email): [DeepMentoringReviewQueue, ...]} for
    every unresolved roster-link review row already on these
    groups - almost always zero or one entry per key, but a list
    in case more than one was ever somehow raised for the same
    row."""

    if not group_ids:
        return {}

    rows = db.execute(
        select(DeepMentoringReviewQueue).where(
            DeepMentoringReviewQueue.kind == "roster_link",
            DeepMentoringReviewQueue.group_id.in_(group_ids),
            DeepMentoringReviewQueue.resolved_at.is_(None),
        )
    ).scalars().all()

    by_key: dict = {}
    for row in rows:
        by_key.setdefault((row.group_id, row.raw_email), []).append(row)

    return by_key


def _resolution_text(link) -> str:

    text = (
        f"Linked via {link.method} to '{link.participant['name']}' "
        f"({link.participant['email']})."
    )

    if link.note:
        text += f" {link.note}"

    return text


def import_roster_links(db: Session, links: list, imported_by: str) -> dict:
    """
    links: roster_linker.link_roster()'s output.

    imported_by: who/what ran this import - stored as
    group_members.added_by and, if this run resolves any open
    roster-link review rows, as their resolved_by. An operator's
    own identity for a manual run, or a fixed, self-describing
    string for an automated one - never blank, same provenance
    requirement as resolutions.csv's resolved_by (see
    cli.load_resolutions()).

    A linked row (any method, including manual_override) gets a
    group membership (inserted if new) and, if an earlier run left
    an open roster-link review row for this exact roster row, that
    review row is resolved - never left open, never silently
    deleted, never duplicated. An unlinked row gets a review row
    instead (only if one isn't already open for it) - never a
    participant, never a group membership; the same exclusion
    Phase 1's workbook already applies on the Main/company sheets.

    Commits once at the end (all-or-nothing for one import run)
    and returns a summary dict. groups_created/groups_reused count
    DISTINCT groups, not roster rows - two rows in the same group
    only ever create or reuse that group once.
    """

    if not imported_by or not imported_by.strip():
        raise ValueError("import_roster_links() needs a non-blank imported_by.")

    groups_by_code, created_codes = _load_or_create_groups(db, links)
    group_ids = [group.id for group in groups_by_code.values()]

    existing_member_pairs = _load_existing_member_pairs(db, group_ids)
    existing_roster_links = _load_existing_roster_links(db, group_ids)
    open_reviews_by_key = _load_open_reviews_by_key(db, group_ids)
    linked_roster_emails = {
        (row.group_id, row.roster_email) for row in existing_roster_links.values()
    }

    members_created = 0
    members_existing = 0
    roster_links_created = 0
    roster_links_updated = 0
    review_rows_created = 0
    review_rows_existing = 0
    review_rows_resolved = 0
    existing_links_kept = 0
    unlinked = 0

    # Linked links only, deferred to a second pass below - a
    # DeepMentoringRosterLink row's composite FK checks against a
    # REAL group_members row, not one still pending in this
    # Session's identity map, so every new GroupMember has to be
    # flushed before any roster-link row referencing it is added.
    # One flush for the whole batch, not one per row.
    linked_for_roster_links = []

    for link in links:

        roster_row = link.roster_row
        group = groups_by_code[roster_row["group"]]
        raw_email = roster_row["email"] or None
        key = (group.id, raw_email)

        if link.method == "unlinked":

            if (
                link.review_code == SURNAME_MISMATCH_CODE
                and (group.id, roster_row["email"]) in linked_roster_emails
            ):
                existing_links_kept += 1
                continue

            unlinked += 1

            if key in open_reviews_by_key:
                review_rows_existing += 1
                continue

            db.add(DeepMentoringReviewQueue(
                group_id=group.id,
                scheduled_session_id=None,
                kind="roster_link",
                raw_name=roster_row["name"],
                raw_email=raw_email,
                reason=link.review_reason,
                candidates=link.candidates,
            ))
            review_rows_created += 1
            continue

        pair = (group.id, link.participant["id"])

        if pair in existing_member_pairs:
            members_existing += 1
        else:
            db.add(GroupMember(
                group_id=group.id, participant_id=link.participant["id"],
                added_by=imported_by,
            ))
            existing_member_pairs.add(pair)
            members_created += 1

        linked_for_roster_links.append((link, group, pair))

        for review_row in open_reviews_by_key.pop(key, []):
            review_row.resolved_at = utcnow()
            review_row.resolved_by = imported_by
            review_row.resolution = _resolution_text(link)
            review_rows_resolved += 1

    if linked_for_roster_links:
        db.flush()

    for link, group, pair in linked_for_roster_links:

        roster_row = link.roster_row
        roster_link_row = existing_roster_links.get(pair)

        if roster_link_row is None:
            db.add(DeepMentoringRosterLink(
                group_id=group.id, participant_id=link.participant["id"],
                roster_email=roster_row["email"], roster_name=roster_row["name"],
                link_method=link.method, link_score=link.score,
                imported_by=imported_by, imported_at=utcnow(),
            ))
            roster_links_created += 1
        else:
            roster_link_row.roster_email = roster_row["email"]
            roster_link_row.roster_name = roster_row["name"]
            roster_link_row.link_method = link.method
            roster_link_row.link_score = link.score
            roster_link_row.imported_by = imported_by
            roster_link_row.imported_at = utcnow()
            roster_links_updated += 1

    db.commit()

    return {
        "roster_rows": len(links),
        "groups_created": len(created_codes),
        "groups_reused": len(groups_by_code) - len(created_codes),
        "members_created": members_created,
        "members_existing": members_existing,
        "roster_links_created": roster_links_created,
        "roster_links_updated": roster_links_updated,
        "review_rows_created": review_rows_created,
        "review_rows_existing": review_rows_existing,
        "review_rows_resolved": review_rows_resolved,
        "existing_links_kept": existing_links_kept,
        "unlinked": unlinked,
        "rows_skipped": unlinked,
    }
