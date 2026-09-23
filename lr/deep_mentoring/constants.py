"""
=========================================================
Learning Report Automation

Module:
    lr/deep_mentoring/constants.py

Purpose:
    Shared constants for the Deep Mentoring pipeline - roster
    sheet/column names and the Zoom export's column names.
    Kept separate from config/schema.py and
    config/participant_schema.py on purpose: those define the
    monthly Learning Report's shapes, and Deep Mentoring's
    roster and Zoom export use different column names
    (e.g. "Name (original name)" vs "User Name (Original
    Name)") - merging them would risk the monthly parser
    silently accepting a Deep Mentoring file or vice versa.

Version:
    v1.0.0

Author:
    Krishna Sharma
=========================================================
"""

# Only these sheets hold one row per participant. Raw, "Cleaned
# DMS database" and Summary are working/derived sheets in the
# same workbook and must never be read as roster rows.
ROSTER_SHEETS = ["AI", "BDA", "BLC", "CC", "CS", "IOT", "RPA"]

ROSTER_NAME_COLUMN = "Your Full Name"
ROSTER_EMAIL_COLUMN = "Your Registered Email ID"
ROSTER_GROUP_COLUMN = "DMS Group"

# Free text, never shown as a participant's company (that always
# comes from the linked Postgres record) - read only as a
# corroborating signal when linking a roster row to a participant
# (see roster_linker.py).
ROSTER_ORGANIZATION_COLUMN = "Your organization Name"

# The AI sheet alone has a hand-filled reference column from
# before this pipeline existed. Read only as a cross-check on
# Warnings (see matcher.py) - never as data to import.
ROSTER_REFERENCE_SESSION_1_COLUMN = "DM Session 1"

# Deep Mentoring's Zoom exports have no "Attendee Details"
# banner row and a narrower column set than the monthly
# ZOOM_COLUMNS (config/schema.py) - a separate constant, not a
# variant of that one, so the monthly parser is never tempted
# to accept both shapes.
DM_ZOOM_COLUMNS = {
    "name": "Name (original name)",
    "email": "Email",
    "minutes": "Total duration (minutes)",
    "guest": "Guest",
}

# D4: skipped entirely, never surfaced on Review - the host
# account posting attendance on behalf of Nasscom Foundation.
SKIP_EMAIL_DOMAIN = "nasscomfoundation.org"

# D1: technology comes from the group; filenames are only ever
# used as a soft warning cross-check, never to choose a group
# (see matcher.py's filename_mismatch_warning). Longer, more
# specific phrases are checked before their short code so a
# 3-letter code doesn't spuriously match inside an unrelated
# word.
TECHNOLOGY_FILENAME_ALIASES = {
    "AI": ["artificial intelligence", "ai"],
    "BDA": ["big data", "bda"],
    "BLC": ["block chain", "blockchain", "blc"],
    "CC": ["cloud computing", "cc"],
    "CS": ["cyber security", "cybersecurity", "cs"],
    "IOT": ["iot"],
    "RPA": ["rpa"],
}
