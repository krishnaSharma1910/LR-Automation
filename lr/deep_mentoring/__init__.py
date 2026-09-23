"""
=========================================================
Learning Report Automation

Module:
    lr/deep_mentoring

Purpose:
    Deep Mentoring attendance tallying - a separate program
    from the monthly Learning Report (participants split into
    small per-technology groups with their own numbered
    sessions, tallied by hand in Excel today). This package is
    deliberately self-contained: it reads participants/companies
    from Postgres READ-ONLY and never touches
    attendance_records, reporting_cycles, roster snapshots,
    unmatched_attendees or the monthly exporters. See
    ROADMAP.md and the Phase 0/1 handoff notes for the full
    brief this was built against.

Version:
    v1.0.0

Author:
    Krishna Sharma
=========================================================
"""
