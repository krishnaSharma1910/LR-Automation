"""
=========================================================
Learning Report Automation

Module:
    roster_sync.py

Purpose:
    Safely re-runnable sync of companies, technologies,
    participants, and reconciliation mappings from their
    Excel/config sources into the database.

    This is deliberately separate from lr/db/backfill.py's
    historical-attendance step: reprocessing the three already-
    completed workbooks is genuinely one-time (new cycles flow
    through lr/db/write_path.py automatically as they're
    processed), but the roster itself keeps changing - new
    hires, drop-outs, corrected emails - so re-syncing it needs
    to be something you can run again and again without it
    crashing on what it already loaded last time.

    backfill.py's initial setup and this module's ongoing sync
    call the exact same functions, so "first run" and "later
    re-sync" can't quietly drift into two different behaviors.

    sync_participants() is the one that matters most: it diffs
    against what's already in the database rather than blindly
    inserting, so a participant who's already there gets
    updated in place (with an audit trail) instead of a
    duplicate-email crash, and anyone who's dropped off the
    roster gets marked is_active=False rather than deleted -
    their historical AttendanceRecords stay intact either way.

    Internal participants - an email on a domain listed in
    ROSTER_SYNC_EXEMPT_DOMAINS (default nasscomfoundation.org),
    such as the send-engine pilot participant - are never in the
    master roster file by design, so they are exempt from that
    "absent, so deactivate" step. Everything else about the sync
    applies to them as usual, including updates when they do
    appear in the roster.

Usage:
    python -m lr.db.roster_sync

Version:
    v1.0.0

Author:
    Krishna Sharma
=========================================================
"""

import os
import re
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy import select

from config.company_sheet_mapping import COMPANY_SHEET_MAPPING
from config.technologies import TECHNOLOGY_KEYWORDS
from config.rules import ATTENDANCE_RULES
from config.settings import MASTER_DIR

from lr.core.logger import Logger
from lr.parsers.participant_parser import ParticipantParser
from lr.parsers.reconciliation_parser import ReconciliationParser
from lr.reports.company_report import normalize_text

from lr.db.session import get_session
from lr.db.models import (
    Company,
    Technology,
    TechnologyAlias,
    Participant,
    ParticipantAuditLog,
    ReconciliationMapping,
)


# PLS and Role Model used to share one Technology row/report column,
# on the assumption that only one of the two would ever be scheduled
# in a given month (see the "Superseded" note on Technology.name and
# TechnologyAlias in lr/db/models.py). September 2026 proved that
# assumption false - both ran in the same cycle, and the shared row
# meant whichever file was processed second silently overwrote every
# attendance record the first one had just written. They are now
# independent technologies, each with its own row.
#
# Left as an empty dict, not deleted: sync_technologies() below also
# RETRACTS any TechnologyAlias no longer listed here, so if a genuine
# shared-column pair is ever needed again, adding it here is enough -
# the retraction path stays exercised either way.
CANONICAL_ALIAS_PAIRS = {}

# Comma-separated email domains whose participants a roster sync
# never deactivates for being absent from the master roster file.
# Read on every sync, not at import, so a change takes effect on
# the next run.
EXEMPT_DOMAINS_ENV = "ROSTER_SYNC_EXEMPT_DOMAINS"
DEFAULT_EXEMPT_DOMAINS = "nasscomfoundation.org"


def exempt_domains() -> frozenset[str]:
    """
    The configured exempt domains, lower-cased. Unset means the
    default; set to an empty string, no domain is exempt.
    """

    raw = os.environ.get(EXEMPT_DOMAINS_ENV)

    if raw is None:
        raw = DEFAULT_EXEMPT_DOMAINS

    return frozenset(
        domain.strip().lower().lstrip("@")
        for domain in raw.split(",")
        if domain.strip().strip("@")
    )


def is_exempt_from_deactivation(email: str | None, domains) -> bool:
    """
    True only when the part after the last "@" is exactly one of
    `domains`, ignoring case - "x@nasscomfoundation.org.evil.com"
    and "x@mail.nasscomfoundation.org" are not exempt.
    """

    if not email or "@" not in email:
        return False

    return email.rsplit("@", 1)[1].strip().lower() in domains


# =========================================================
# Companies
# =========================================================

def sync_companies(session) -> dict:
    """
    Returns {company_name: Company}. Idempotent - an existing
    company is left as-is (company identity/worksheet mapping
    is config-driven, not something that changes via roster
    edits).
    """

    existing = {
        company.name: company
        for company in session.execute(select(Company)).scalars()
    }

    created = 0

    for company_name, worksheet_name in COMPANY_SHEET_MAPPING.items():

        if company_name in existing:
            continue

        company = Company(name=company_name, worksheet_name=worksheet_name)

        session.add(company)
        existing[company_name] = company
        created += 1

    session.flush()

    Logger.success(
        f"Companies: {created} created, "
        f"{len(existing) - created} already present"
    )

    return existing


# =========================================================
# Technologies
# =========================================================

def sync_technologies(session) -> dict:
    """
    Returns {normalized_name_or_alias: Technology}. Idempotent,
    and also re-syncs max_minutes for an already-existing
    technology if config/rules.py's cap has changed since it
    was first created (this really happened once already - the
    PLS/Role Model cap moved from 120 to 110 - so this can't be
    a create-once-and-forget value).

    Also retracts any TechnologyAlias no longer listed in
    CANONICAL_ALIAS_PAIRS (below) - necessary, not just tidy: a
    leftover alias row would otherwise keep overriding a freshly
    created real Technology row of the same name, since the
    lookup this function builds applies aliases AFTER real names
    (same order build_technology_lookup() in write_path.py uses).
    This is exactly how PLS and Role Model were un-shared in
    2026-10: removing "Role Model" from CANONICAL_ALIAS_PAIRS
    alone would silently do nothing without this.
    """

    aliased_away = {
        alias
        for aliases in CANONICAL_ALIAS_PAIRS.values()
        for alias in aliases
    }

    existing_technologies = {
        technology.name: technology
        for technology in session.execute(select(Technology)).scalars()
    }

    existing_aliases = list(
        session.execute(select(TechnologyAlias)).scalars()
    )

    existing_alias_names = {alias.alias_name for alias in existing_aliases}

    created_technologies = 0
    updated_caps = 0

    for name in TECHNOLOGY_KEYWORDS:

        if name in aliased_away:
            continue

        max_minutes = ATTENDANCE_RULES.get(name, {}).get("max_minutes")

        technology = existing_technologies.get(name)

        if technology is None:

            technology = Technology(name=name, max_minutes=max_minutes)

            session.add(technology)
            existing_technologies[name] = technology
            created_technologies += 1

        elif technology.max_minutes != max_minutes:

            technology.max_minutes = max_minutes
            updated_caps += 1

    session.flush()

    lookup = {
        normalize_text(name): technology
        for name, technology in existing_technologies.items()
    }

    created_aliases = 0

    for canonical_name, aliases in CANONICAL_ALIAS_PAIRS.items():

        technology = existing_technologies.get(canonical_name)

        if technology is None:
            continue

        for alias_name in aliases:

            lookup[normalize_text(alias_name)] = technology

            if alias_name in existing_alias_names:
                continue

            session.add(
                TechnologyAlias(
                    technology_id=technology.id, alias_name=alias_name
                )
            )

            created_aliases += 1

    # Retract any alias no longer configured (see this function's
    # docstring) - must run AFTER the create-missing-technology
    # loop above, so a name just un-aliased (e.g. "Role Model")
    # already has its own real Technology row by the time its
    # stale alias is removed. `lookup` is untouched here: it
    # already reflects the correct mapping for a just-un-aliased
    # name from `existing_technologies` above (its own real row,
    # not the old alias's) - this loop only removes the now-
    # redundant TechnologyAlias database row itself.
    currently_configured_aliases = {
        alias_name
        for aliases in CANONICAL_ALIAS_PAIRS.values()
        for alias_name in aliases
    }

    retired_aliases = 0

    for alias in existing_aliases:

        if alias.alias_name not in currently_configured_aliases:

            session.delete(alias)
            retired_aliases += 1

    session.flush()

    Logger.success(
        f"Technologies: {created_technologies} created, "
        f"{updated_caps} cap(s) updated, {created_aliases} alias(es) created, "
        f"{retired_aliases} alias(es) retired"
    )

    return lookup


# =========================================================
# Participants
# =========================================================

def _clean_phase(value) -> str | None:
    """
    A real phase value is always a non-empty string. A missing
    cell in the source file reaches here as SOMETHING falsy-
    looking but not reliably None - pandas coerces it back to a
    float NaN on read for this column regardless of how it's
    normalized upstream (ParticipantParser.load() explicitly
    leaves this to be handled here, see its own comment), and
    float('nan') is truthy in Python, so a plain `value or None`
    check silently lets it through as a real (garbage) value. Any
    non-string input - NaN included - means "no phase on this
    row".
    """

    if not isinstance(value, str):
        return None

    value = value.strip()

    return value or None


def _counts_as_spoc(spoc_tag, phase: str | None) -> bool:
    """
    The master file tags some people SPOC who are also enrolled
    trainees - it gives them a numbered phase ("Phase 2", "Phase
    1+2") where a pure SPOC has none. They are participants whose
    attendance counts, so they are not stored as SPOCs. Storing the
    raw tag instead made every sync undo the 2026-09-01 fix for
    exactly these people, and their September attendance was marked
    Ignored.
    """

    enrolled = bool(phase) and bool(re.search(r"\d", phase))

    return bool(spoc_tag) and not enrolled


def _find_master_file() -> Path:

    master_file = next(
        (
            candidate
            for candidate in (
                MASTER_DIR / "Participant_Master.xlsx",
                MASTER_DIR / "Participant_Master.csv"
            )
            if candidate.exists()
        ),
        None
    )

    if master_file is None:
        raise FileNotFoundError(
            "Participant_Master.xlsx / .csv not found in data/master."
        )

    return master_file


def sync_participants(
    session, companies: dict, changed_by: str = "roster_sync"
) -> dict:
    """
    Diffs Participant_Master.xlsx against the database and
    applies exactly the changes needed, each one logged to
    participant_audit_log:

    - a roster row not yet in the database -> created
    - a matched row whose company/name/SPOC flag/phase differs
      from the database -> updated field-by-field
    - a database participant previously marked inactive who's
      back in the roster -> reactivated
    - an active database participant no longer in the roster
      -> marked is_active=False (never deleted - their
      AttendanceRecords stay intact and attributable) - unless
      their email is on an exempt domain (exempt_domains()), in
      which case they stay active and are counted separately as
      exempt_not_deactivated

    program_phase is synced like any other field when the source
    file provides one; a blank/missing phase on a row (e.g. a
    SPOC, who has no phase in the source) is left as whatever the
    participant already had rather than being blanked out - a
    roster sync should never erase a real answer with "we don't
    know".

    Safe to run repeatedly: running it twice in a row with no
    roster changes produces zero creates/updates/deactivations.
    """

    master_file = _find_master_file()

    participant_df, stats = ParticipantParser.load(master_file)

    Logger.info(
        f"Read {stats['unique_participants']} unique participants "
        f"from {master_file.name}"
    )

    company_name_by_id = {
        company.id: name for name, company in companies.items()
    }

    existing_by_email = {
        participant.email: participant
        for participant in session.execute(select(Participant)).scalars()
    }

    seen_emails = set()

    created = 0
    updated = 0
    reactivated = 0
    skipped_unmapped_company = 0

    for _, row in participant_df.iterrows():

        email = row["email"]
        company = companies.get(row["company"])

        if company is None:
            skipped_unmapped_company += 1
            continue

        seen_emails.add(email)

        phase = _clean_phase(row["program_phase"])
        is_spoc = _counts_as_spoc(row["is_spoc"], phase)

        participant = existing_by_email.get(email)

        if participant is None:

            participant = Participant(
                company_id=company.id,
                name=row["participant_name"],
                email=email,
                is_spoc=is_spoc,
                is_active=True,
                program_phase=phase
            )

            session.add(participant)
            session.flush()

            session.add(
                ParticipantAuditLog(
                    participant_id=participant.id,
                    changed_by=changed_by,
                    field="created",
                    old_value=None,
                    new_value=email,
                    source="roster_sync"
                )
            )

            existing_by_email[email] = participant
            created += 1

            continue

        changed = False

        field_changes = [
            (
                "company",
                company_name_by_id.get(participant.company_id),
                row["company"],
                lambda: setattr(participant, "company_id", company.id)
            ),
            (
                "name",
                participant.name,
                row["participant_name"],
                lambda: setattr(participant, "name", row["participant_name"])
            ),
            (
                "is_spoc",
                str(participant.is_spoc),
                str(is_spoc),
                lambda: setattr(participant, "is_spoc", is_spoc)
            ),
        ]

        # A blank phase on this row (e.g. a SPOC, who has none in
        # the source) is "we don't know", not "clear it" - only a
        # real value ever overwrites what's already there.
        if phase:

            field_changes.append((
                "program_phase",
                participant.program_phase,
                phase,
                lambda: setattr(participant, "program_phase", phase)
            ))

        for field, old_value, new_value, apply in field_changes:

            if old_value == new_value:
                continue

            apply()

            session.add(
                ParticipantAuditLog(
                    participant_id=participant.id,
                    changed_by=changed_by,
                    field=field,
                    old_value=str(old_value),
                    new_value=str(new_value),
                    source="roster_sync"
                )
            )

            changed = True

        if not participant.is_active:

            participant.is_active = True

            session.add(
                ParticipantAuditLog(
                    participant_id=participant.id,
                    changed_by=changed_by,
                    field="is_active",
                    old_value="False",
                    new_value="True",
                    source="roster_sync"
                )
            )

            reactivated += 1

        if changed:
            updated += 1

    deactivated = 0
    exempt_participant_ids = []

    domains = exempt_domains()

    for email, participant in existing_by_email.items():

        if email in seen_emails or not participant.is_active:
            continue

        if is_exempt_from_deactivation(email, domains):
            exempt_participant_ids.append(participant.id)
            continue

        participant.is_active = False

        session.add(
            ParticipantAuditLog(
                participant_id=participant.id,
                changed_by=changed_by,
                field="is_active",
                old_value="True",
                new_value="False",
                source="roster_sync"
            )
        )

        deactivated += 1

    session.commit()

    Logger.success(
        f"Participants: {created} created, {updated} updated, "
        f"{reactivated} reactivated, {deactivated} deactivated "
        f"(no longer in roster)"
    )

    if exempt_participant_ids:
        Logger.info(
            f"Kept {len(exempt_participant_ids)} internal participant(s) "
            f"active although absent from the roster "
            f"({EXEMPT_DOMAINS_ENV}: {', '.join(sorted(domains))}) - "
            f"participant id(s) {', '.join(map(str, sorted(exempt_participant_ids)))}"
        )

    if skipped_unmapped_company:
        Logger.warning(
            f"Skipped {skipped_unmapped_company} roster row(s) whose "
            f"company has no worksheet mapping"
        )

    return {
        "created": created,
        "updated": updated,
        "reactivated": reactivated,
        "deactivated": deactivated,
        "exempt_not_deactivated": len(exempt_participant_ids),
        "exempt_participant_ids": sorted(exempt_participant_ids),
        "skipped_unmapped_company": skipped_unmapped_company,
    }


# =========================================================
# Reconciliation mappings
# =========================================================

def sync_reconciliation_mappings(
    session, changed_by: str = "roster_sync"
) -> dict:
    """
    Adds any Reconciliation_Master.xlsx row not already known
    to the database. Idempotent - an existing zoom_email mapping
    is left untouched (it may have since been superseded or
    corrected directly via lr/db/participant_admin.py, and a
    blind re-import shouldn't clobber that).
    """

    reconciliation_file = MASTER_DIR / "Reconciliation_Master.xlsx"

    if not reconciliation_file.exists():
        Logger.warning("No Reconciliation_Master.xlsx found - skipping")
        return {"created": 0, "skipped_existing": 0, "unresolved": 0}

    reconciliation_df = ReconciliationParser.load(reconciliation_file)

    existing_emails = {
        mapping.source_email
        for mapping in session.execute(select(ReconciliationMapping)).scalars()
    }

    participants_by_email = {
        participant.email: participant
        for participant in session.execute(select(Participant)).scalars()
    }

    created = 0
    skipped_existing = 0
    unresolved = 0

    for _, row in reconciliation_df.iterrows():

        if row["zoom_email"] in existing_emails:
            skipped_existing += 1
            continue

        participant = participants_by_email.get(row["registered_email"])

        if participant is None:
            unresolved += 1
            continue

        session.add(
            ReconciliationMapping(
                source_email=row["zoom_email"],
                registered_participant_id=participant.id,
                reason="Synced from Reconciliation_Master.xlsx",
                approved_by=changed_by,
                approved_at=datetime.now(timezone.utc),
                active=True
            )
        )

        created += 1

    session.commit()

    Logger.success(
        f"Reconciliation mappings: {created} created, "
        f"{skipped_existing} already present"
    )

    if unresolved:
        Logger.warning(
            f"{unresolved} mapping(s) pointed at an email not found in "
            f"the current roster - skipped"
        )

    return {
        "created": created,
        "skipped_existing": skipped_existing,
        "unresolved": unresolved,
    }


# =========================================================
# Orchestration
# =========================================================

def sync_roster(session, changed_by: str = "roster_sync") -> dict:

    companies = sync_companies(session)
    technology_lookup = sync_technologies(session)
    participant_stats = sync_participants(session, companies, changed_by)
    reconciliation_stats = sync_reconciliation_mappings(session, changed_by)

    return {
        "companies": companies,
        "technology_lookup": technology_lookup,
        "participants": participant_stats,
        "reconciliation": reconciliation_stats,
    }


if __name__ == "__main__":

    db_session = get_session()

    sync_roster(db_session)

    db_session.close()
