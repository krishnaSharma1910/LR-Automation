"""
=========================================================
Learning Report Automation

Module:
    analytics_service.py

Purpose:
    Aggregate views over the same AttendanceRecord/Participant
    data every other page reads - nothing here is a new source
    of truth, just different summaries of what's already in the
    database. Backs the frontend Analytics page.

    Excludes SPOC and inactive participants throughout, matching
    "Active participants" everywhere else in the app - a SPOC's
    attendance is never counted toward anyone's tally (see
    AttendanceRecord.status "Ignored" for SPOCs, applied at
    report-generation time), so including them here would count
    people the rest of the app deliberately never counts.

    Reuses CompanyReport.apply_cap() for the same reason
    attendance_service.py does: the per-technology minute cap is
    a single rule that must be applied identically everywhere a
    reported (as opposed to raw) minute value is shown, not
    re-derived per caller.

Version:
    v1.0.0

Author:
    Krishna Sharma
=========================================================
"""

import threading
import time
from collections import defaultdict

from sqlalchemy import select
from sqlalchemy.orm import Session

from lr.reports.company_report import CompanyReport
from lr.db.models import (
    AttendanceRecord,
    Participant,
    Company,
    Technology,
    ReportingCycle,
)

MONTH_ORDER = {
    "January": 1, "February": 2, "March": 3, "April": 4,
    "May": 5, "June": 6, "July": 7, "August": 8,
    "September": 9, "October": 10, "November": 11, "December": 12,
}

TOP_COMPANIES = 6
TOP_PARTICIPANTS = 10

# LMS is stored as a Technology row so the pipeline can write
# attendance against it like any other column, but it isn't a
# taught session - it's self-paced portal time from the LMS
# engagement export. Mixing it into a "time spent per
# technology" comparison is apples-to-oranges (and it dominates
# the chart, since portal time is uncapped where session
# technologies are capped), so it's reported on its own instead.
PORTAL_TECHNOLOGY_NAME = "LMS"

# Company engagement is ranked by attendance RATE, not raw
# minutes - raw totals just re-rank companies by headcount, which
# the participants-by-company chart already shows. A rate needs a
# meaningful denominator though: one participant who attended
# their single session would otherwise sit at 100% above a
# 200-person company at 45%. Companies below this many
# participants are still returned, but flagged so the UI can say
# so rather than silently dropping or silently mis-ranking them.
MIN_PARTICIPANTS_FOR_RANKING = 3
TOP_ENGAGED_COMPANIES = 8


# Everything below is derived - it reads the same rows every other
# page reads and computes summaries from them, so an identical call
# a second apart does identical work for an identical answer. That
# work is the most expensive read in the app (it loads every active
# participant and all their attendance and aggregates in Python),
# and the page it backs is opened far more often than the data
# behind it actually changes.
#
# So the result is held. Any successful write to the API clears it
# (see lr/api/app.py's invalidate-on-write middleware) - one place,
# rather than a call at each of the eight or so write paths that
# could move these numbers, where the one that got missed would
# quietly serve a wrong total. The TTL is a second line of defence
# for anything that changes the data without going through this
# API at all, like the CLI pipeline writing directly to the
# database.
_CACHE_TTL_SECONDS = 300

_cache_lock = threading.Lock()
_cached_overview: dict | None = None
_cached_at: float = 0.0


def invalidate_overview() -> None:
    """Drops the cached overview so the next request recomputes."""

    global _cached_overview

    with _cache_lock:
        _cached_overview = None


def get_overview(db: Session) -> dict:

    global _cached_overview, _cached_at

    with _cache_lock:
        if (
            _cached_overview is not None
            and time.monotonic() - _cached_at < _CACHE_TTL_SECONDS
        ):
            return _cached_overview

    # Deliberately computed outside the lock. Holding it would make
    # every concurrent request queue behind this one; the worst case
    # here is instead that two requests arriving together both
    # compute, which wastes a little work but stays correct.
    overview = _compute_overview(db)

    with _cache_lock:
        _cached_overview = overview
        _cached_at = time.monotonic()

    return overview


def _compute_overview(db: Session) -> dict:

    participants = db.execute(
        select(Participant).where(
            Participant.is_active == True,  # noqa: E712
            Participant.is_spoc == False,  # noqa: E712
        )
    ).scalars().all()

    participant_by_id = {p.id: p for p in participants}

    companies = {c.id: c for c in db.execute(select(Company)).scalars()}
    technologies = {t.id: t for t in db.execute(select(Technology)).scalars()}
    cycles = {c.id: c for c in db.execute(select(ReportingCycle)).scalars()}

    records = (
        db.execute(
            select(AttendanceRecord).where(
                AttendanceRecord.participant_id.in_(participant_by_id.keys())
            )
        ).scalars().all()
        if participant_by_id else []
    )

    # -----------------------------------------------------
    # Participants by company
    # -----------------------------------------------------

    company_counts: dict[str, int] = defaultdict(int)

    for participant in participants:

        company = companies.get(participant.company_id)

        if company is not None:
            company_counts[company.name] += 1

    participants_by_company = _top_n_with_other(company_counts, TOP_COMPANIES)

    # -----------------------------------------------------
    # Attendance-driven aggregates: per technology, per
    # participant, per cycle, per status - one pass over
    # records rather than four separate queries.
    # -----------------------------------------------------

    # Every per-technology and per-company aggregate is keyed by
    # (cycle_id, name) rather than name alone. That's what lets the
    # UI's "filter by cycle" dropdowns work without a round trip
    # per selection: the whole-programme view is just the same
    # buckets rolled up over every cycle (see _roll_up below).
    tech_minutes: dict[tuple[int, str], int] = defaultdict(int)
    tech_attendees: dict[tuple[int, str], int] = defaultdict(int)

    company_present: dict[tuple[int, str], int] = defaultdict(int)
    company_absent: dict[tuple[int, str], int] = defaultdict(int)
    company_minutes: dict[tuple[int, str], int] = defaultdict(int)
    company_people: dict[tuple[int, str], set] = defaultdict(set)

    participant_total_minutes: dict[int, int] = defaultdict(int)
    participant_session_count: dict[int, int] = defaultdict(int)
    cycle_total_minutes: dict[int, int] = defaultdict(int)
    status_counts: dict[str, int] = defaultdict(int)

    portal_total_minutes = 0
    portal_attendee_count = 0
    session_total_minutes = 0
    participants_with_session_time: set[int] = set()

    for record in records:

        status_counts[record.status] += 1

        cycle_id = record.reporting_cycle_id

        record_participant = participant_by_id.get(record.participant_id)
        record_company = (
            companies.get(record_participant.company_id)
            if record_participant else None
        )
        company_name = record_company.name if record_company else None

        # Counted before the Present-only filter below, because a
        # rate needs its denominator: absences are exactly what
        # makes an attendance rate mean anything.
        if company_name:
            key = (cycle_id, company_name)
            company_people[key].add(record.participant_id)
            if record.status == "Present":
                company_present[key] += 1
            elif record.status == "Absent":
                company_absent[key] += 1

        if record.status != "Present":
            continue

        technology = technologies.get(record.technology_id)

        if technology is None:
            continue

        reported = CompanyReport.apply_cap(record.raw_minutes, technology.max_minutes)

        if not isinstance(reported, (int, float)):
            continue

        # Portal time is still counted toward a participant's own
        # total engagement (and the per-cycle trend) - it's real
        # learning time. It's only held out of the per-technology
        # comparison, which is about taught sessions.
        participant_total_minutes[record.participant_id] += reported
        cycle_total_minutes[cycle_id] += reported

        if technology.name == PORTAL_TECHNOLOGY_NAME:
            portal_total_minutes += reported
            portal_attendee_count += 1
            continue

        tech_minutes[(cycle_id, technology.name)] += reported
        tech_attendees[(cycle_id, technology.name)] += 1
        session_total_minutes += reported
        participants_with_session_time.add(record.participant_id)
        participant_session_count[record.participant_id] += 1

        if company_name:
            company_minutes[(cycle_id, company_name)] += reported

    minutes_by_technology = _build_technology_rows(
        tech_minutes, tech_attendees, cycle_id=None
    )

    top_participants = []

    for participant_id, total in sorted(
        participant_total_minutes.items(), key=lambda kv: kv[1], reverse=True
    )[:TOP_PARTICIPANTS]:

        participant = participant_by_id.get(participant_id)

        if participant is None:
            continue

        company = companies.get(participant.company_id)

        top_participants.append({
            "participant_name": participant.name,
            "company_name": company.name if company else None,
            "total_minutes": total,
        })

    ordered_cycles = sorted(
        cycles.values(),
        key=lambda cycle: (cycle.year, MONTH_ORDER.get(cycle.month, 0))
    )

    engagement_by_cycle = [
        {
            "label": f"{cycle.month} {cycle.year}",
            "total_minutes": cycle_total_minutes.get(cycle.id, 0),
        }
        for cycle in ordered_cycles
    ]

    attendance_status_breakdown = [
        {"status": status, "count": count}
        for status, count in sorted(
            status_counts.items(), key=lambda kv: kv[1], reverse=True
        )
    ]

    # "Attendance rate" deliberately only weighs Present against
    # Absent. Ignored/Review records aren't a participant failing
    # to show up - they're rows the pipeline couldn't attribute
    # yet (Review) or is required to exclude (Ignored/SPOC), so
    # counting them as absences would understate a real rate.
    present_count = status_counts.get("Present", 0)
    absent_count = status_counts.get("Absent", 0)
    decided = present_count + absent_count

    attendance_rate = round((present_count / decided) * 100) if decided else 0

    # Averaged over participants who actually attended at least
    # one session, not the whole roster - dividing by everyone
    # (including people who never attended anything) answers a
    # different question than "how long does an attendee spend".
    average_session_minutes = (
        round(session_total_minutes / len(participants_with_session_time))
        if participants_with_session_time else 0
    )

    # How engagement is distributed across the roster, rather than
    # how much there is in total - a high average can still hide a
    # majority who never attended anything, which is exactly the
    # thing worth seeing. Counts every active non-SPOC participant,
    # including those with no sessions at all.
    # Six bands, not four: this feeds a radar chart, and six axes
    # give it a readable hexagon where four collapse into a
    # diamond. The extra granularity is real information anyway -
    # it separates "showed up a couple of times" from "attends
    # most things", which a single 6+ bucket flattened.
    bands = [
        ("None", 0, 0),
        ("1-2", 1, 2),
        ("3-4", 3, 4),
        ("5-6", 5, 6),
        ("7-8", 7, 8),
        ("9+", 9, None),
    ]

    participation_bands = []

    for label, low, high in bands:

        count = sum(
            1 for participant in participants
            if low <= participant_session_count.get(participant.id, 0)
            and (high is None or participant_session_count.get(participant.id, 0) <= high)
        )

        participation_bands.append({"label": label, "count": count})

    engagement_by_company = _build_company_rows(
        company_present, company_absent, company_minutes, company_people,
        cycle_id=None
    )

    # Per-cycle variants of the two filterable charts, keyed by
    # cycle id as a string (JSON object keys are always strings).
    cycle_ids = [cycle.id for cycle in ordered_cycles]

    minutes_by_technology_by_cycle = {
        str(cid): _build_technology_rows(tech_minutes, tech_attendees, cycle_id=cid)
        for cid in cycle_ids
    }

    engagement_by_company_by_cycle = {
        str(cid): _build_company_rows(
            company_present, company_absent, company_minutes, company_people,
            cycle_id=cid
        )
        for cid in cycle_ids
    }

    return {
        "cycles": [
            {"id": cycle.id, "label": f"{cycle.month} {cycle.year}"}
            for cycle in ordered_cycles
        ],
        "minutes_by_technology_by_cycle": minutes_by_technology_by_cycle,
        "engagement_by_company_by_cycle": engagement_by_company_by_cycle,
        "total_active_participants": len(participants),
        "session_total_minutes": session_total_minutes,
        "average_session_minutes": average_session_minutes,
        "attendance_rate": attendance_rate,
        "portal_total_minutes": portal_total_minutes,
        "portal_attendee_count": portal_attendee_count,
        "participants_by_company": participants_by_company,
        "participation_bands": participation_bands,
        "engagement_by_company": engagement_by_company,
        "minutes_by_technology": minutes_by_technology,
        "top_participants": top_participants,
        "engagement_by_cycle": engagement_by_cycle,
        "attendance_status_breakdown": attendance_status_breakdown,
    }


def _roll_up(buckets: dict, cycle_id: int | None) -> dict:
    """
    Collapses a {(cycle_id, name): value} map down to
    {name: value}, either for one cycle or summed across all of
    them. Keeps "this cycle" and "whole programme" on exactly one
    code path, so a filtered view can't drift from the unfiltered
    one.
    """

    out: dict = defaultdict(int)

    for (record_cycle_id, name), value in buckets.items():

        if cycle_id is not None and record_cycle_id != cycle_id:
            continue

        if isinstance(value, set):
            if name not in out or not isinstance(out[name], set):
                out[name] = set()
            out[name] |= value
        else:
            out[name] += value

    return out


def _build_technology_rows(tech_minutes, tech_attendees, cycle_id: int | None):

    minutes = _roll_up(tech_minutes, cycle_id)
    attendees = _roll_up(tech_attendees, cycle_id)

    return [
        {
            "technology_name": name,
            "total_minutes": total,
            "average_minutes": (
                round(total / attendees[name]) if attendees.get(name) else 0
            ),
            "attendee_count": attendees.get(name, 0),
        }
        for name, total in sorted(
            minutes.items(), key=lambda kv: kv[1], reverse=True
        )
    ]


def _build_company_rows(
    company_present, company_absent, company_minutes, company_people,
    cycle_id: int | None,
):

    present = _roll_up(company_present, cycle_id)
    absent = _roll_up(company_absent, cycle_id)
    minutes = _roll_up(company_minutes, cycle_id)
    people = _roll_up(company_people, cycle_id)

    rows = []

    for name, people_set in people.items():

        decided = present.get(name, 0) + absent.get(name, 0)

        if not decided:
            continue

        participant_count = len(people_set)

        rows.append({
            "company_name": name,
            "participant_count": participant_count,
            "attendance_rate": round((present.get(name, 0) / decided) * 100),
            "total_minutes": minutes.get(name, 0),
            "is_small_sample": participant_count < MIN_PARTICIPANTS_FOR_RANKING,
        })

    # Small-sample companies sort last regardless of their rate,
    # so a one-person 100% can't outrank a large company that's
    # genuinely more engaged - they're still listed, just not
    # allowed to top the chart on a single data point.
    rows.sort(key=lambda row: (row["is_small_sample"], -row["attendance_rate"]))

    return rows[:TOP_ENGAGED_COMPANIES]


def _top_n_with_other(counts: dict, n: int) -> list[dict]:
    """
    Collapses a long tail into "Other" - a company-by-company
    donut with 25 slices is unreadable; the top N plus one
    combined remainder slice is what the chart can actually
    show something with.
    """

    items = sorted(counts.items(), key=lambda kv: kv[1], reverse=True)

    top = items[:n]
    rest = items[n:]

    result = [{"label": label, "count": count} for label, count in top]

    if rest:
        result.append({"label": "Other", "count": sum(count for _, count in rest)})

    return result
