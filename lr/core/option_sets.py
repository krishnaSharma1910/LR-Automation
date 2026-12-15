"""
=========================================================
Learning Report Automation

Module:
    option_sets.py

Purpose:
    Dataverse option-set values ported into Postgres, per
    Architecture Contract clause 17. The integers are copied
    verbatim so a value the Campaign Send Engine sends needs no
    translation table in the flow (clause 5).

    Only options something here actually stores are listed.
    Send Status is not ported yet: nothing writes it during the
    transition (see ScheduledSession in lr/db/models.py), and
    Invalidated / Sent (v2) stay unported under clause 18.

    Group Type and SessionType both contain "Deep Mentoring".
    That overlap is deliberately NOT turned into a rule matching
    one to the other until the business says what it should be.

    Migrations write these values out literally rather than
    importing this module, for the same reason as the role list
    (see alembic/versions/d7f3a2c91e40_*.py).

Version:
    v1.0.0

Author:
    Krishna Sharma
=========================================================
"""

GROUP_TYPES: dict[int, str] = {
    100000000: "Company",
    100000001: "Mentoring Group",
    100000002: "Custom List",
}

SESSION_TYPES: dict[int, str] = {
    100000000: "WWRT Company Webinar",
    100000001: "Deep Mentoring",
    100000002: "Monthly Tech",
    100000003: "Assessment",
}

DELIVERY_METHODS: dict[int, str] = {
    100000000: "Calendar Invite",
    100000001: "Email",
}

# Delivery Status is stored as text, not the Dataverse integer:
# Postgres logic reads it (a "sent" row is never downgraded), and
# the Graph send path will add states Dataverse never had. The
# integers are how the send engine reports it on the wire.
DELIVERY_STATUS_FROM_DATAVERSE: dict[int, str] = {
    100000000: "sent",
    100000001: "failed",
}

DELIVERY_STATUSES: frozenset[str] = frozenset(
    DELIVERY_STATUS_FROM_DATAVERSE.values()
)

LIFECYCLE_STATUSES: frozenset[str] = frozenset(
    {"scheduled", "cancelled", "completed"}
)

# How a Teams session is run - decides the meeting settings applied
# after creation (mic on for doubt-clearing, off for a lecture). Not
# session_type: that is Dataverse's programme type (contract D22).
# Homegrown, not a Dataverse option set.
MEETING_FORMATS: frozenset[str] = frozenset({"lecture", "doubt_clearing"})

# The only external system anything references today. The
# send-engine routes resolve Dataverse GUIDs during the
# transition (contract D16); nothing else sets external refs.
EXTERNAL_SYSTEM_DATAVERSE = "dataverse"

# Deep Mentoring Phase 2's own external_system value, for the
# groups it upserts by (external_system, external_ref=<roster
# group code>) - see lr/deep_mentoring/db_import.py. A distinct
# value, never "dataverse": these groups have nothing to do with
# the Campaign Send Engine transition.
EXTERNAL_SYSTEM_DEEP_MENTORING = "deep_mentoring"

# roster_linker.py's RosterLink.method values, minus "unlinked"
# (an unlinked row never gets a deep_mentoring_attendance row -
# see db_import.py). Not Dataverse option sets - homegrown, but
# kept here alongside the others as the one place code and CHECK
# constraints both read from.
DEEP_MENTORING_LINK_METHODS: frozenset[str] = frozenset({
    "exact_email", "name_plus_username", "name_plus_company", "manual_override",
})

# cli.py's review-row "kind" values, shared by workbook.py's
# Review sheet and deep_mentoring_review_queue.
DEEP_MENTORING_REVIEW_KINDS: frozenset[str] = frozenset({
    "roster_link", "zoom_attendee",
})
