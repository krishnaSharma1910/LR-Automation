"""
=========================================================
Learning Report Automation

Module:
    metadata_parser.py

Purpose:
    Extracts metadata from Zoom attendee reports.

Version:
    v1.4.0

Author:
    Krishna Sharma
=========================================================
"""

import csv
import re
from datetime import date
from pathlib import Path

from config.technologies import TECHNOLOGY_KEYWORDS
from lr.metadata.report_metadata import ReportMetadata

MONTH_NAMES = [
    "January", "February", "March", "April", "May", "June", "July",
    "August", "September", "October", "November", "December",
]


class MetadataParser:

    @staticmethod
    def extract(file_path: Path) -> ReportMetadata:

        # Zoom reports are ragged CSVs (field count varies by
        # section), so pandas can't tokenize the whole file at
        # once. The metadata header/value pair is always rows
        # 2-3 (0-based); read only those via csv.reader, which
        # tolerates ragged rows.

        with open(
            file_path,
            mode="r",
            encoding="utf-8-sig",
            errors="replace",
            newline=""
        ) as handle:

            rows = [row for _, row in zip(range(4), csv.reader(handle))]

        if len(rows) < 4:

            raise ValueError(
                f"Metadata block not found in {file_path.name}."
            )

        headers = rows[2]

        values = rows[3]

        metadata = dict(zip(headers, values))

        topic = metadata.get("Topic", "")

        parsed = MetadataParser.parse_topic(topic)

        technology = parsed["technology"]
        cohort = parsed["cohort"]
        phase = parsed["phase"]
        session = parsed["session"]
        month = parsed["month"]
        year = parsed["year"]

        actual_start = metadata.get("Actual Start Time", "")

        month, year, month_note, session_date = MetadataParser._reconcile_month(
            month, year, actual_start
        )

        duration = metadata.get("Actual Duration (minutes)", 0)

        try:

            duration = int(duration)

        except ValueError:

            duration = 0

        return ReportMetadata(

            topic=topic,

            technology=technology,

            cohort=cohort,

            phase=phase,

            session=session,

            month=month,

            year=year,

            meeting_id=metadata.get("Webinar ID", ""),

            actual_start=actual_start,

            duration=duration,

            month_note=month_note,

            session_date=session_date,

        )

    @staticmethod
    def parse_topic(topic: str) -> dict:
        """
        What a Zoom Topic (or a Teams session subject written the
        same way, "WWRT | Cohort 6 | Phase 2 | Cyber Security | ...")
        says: technology ("Unknown" when no keyword matches), cohort,
        phase, session, month and year - "" for anything it leaves out.
        """

        technology = "Unknown"

        topic = topic or ""

        topic_lower = topic.lower()

        for tech, keywords in TECHNOLOGY_KEYWORDS.items():

            if any(
                re.search(
                    r"\b" + re.escape(keyword.lower()) + r"\b",
                    topic_lower
                )
                for keyword in keywords
            ):

                technology = tech

                break

        cohort = ""

        phase = ""

        session = ""

        month = ""

        year = ""

        cohort_match = re.search(r"Cohort\s*(\d+)", topic, re.IGNORECASE)

        if cohort_match:

            cohort = cohort_match.group(1)

        phase_match = re.search(r"Phase\s*(\d+)", topic, re.IGNORECASE)

        if phase_match:

            phase = phase_match.group(1)

        session_match = re.search(r"Session\s*(\d+)", topic, re.IGNORECASE)

        if session_match:

            session = session_match.group(1)

        month_match = re.search(
            r"(January|February|March|April|May|June|July|August|September|October|November|December)",
            topic,
            re.IGNORECASE,
        )

        if month_match:

            month = month_match.group(1)

        year_match = re.search(r"(20\d{2})", topic)

        if year_match:

            year = year_match.group(1)

        return {
            "technology": technology,
            "cohort": cohort,
            "phase": phase,
            "session": session,
            "month": month,
            "year": year,
        }

    @staticmethod
    def _reconcile_month(month: str, year: str, actual_start: str):
        """
        The Topic is typed by whoever schedules the webinar; the
        Actual Start Time is recorded by Zoom. When they name
        different months, the meeting date wins - October 2026's
        Cloud Computing session (held 22/10/2026) was titled
        "August 2026", and trusting the Topic wrote October's
        attendance into the August report.

        Zoom writes the date day-first in these exports
        (23/10/2026), but the order is an account setting. A Topic
        that matches EITHER reading counts as agreeing, so a switch
        to month-first can never move a correctly titled file.

        A Topic that leaves the year or the month out (November
        2026's Cyber Security sessions: "... | Session 6 | November",
        and one with no month at all) takes it from the meeting date,
        with a note saying so.

        Returns (month, year, note, session_date). note is empty when
        nothing was changed. session_date is the day the meeting ran -
        what tells two sessions of one technology in a month apart -
        or None when the start time can't be read, in which case
        month/year are left as the Topic had them.
        """

        match = re.match(r"\s*(\d{1,2})/(\d{1,2})/(\d{4})", actual_start)

        if not match:
            return month, year, "", None

        first, second, start_year = (int(part) for part in match.groups())

        # Day-first first, as every export seen so far is.
        readings = []
        for day, month_number in ((first, second), (second, first)):
            try:
                readings.append(date(start_year, month_number, day))
            except ValueError:
                pass

        if not readings:
            return month, year, "", None

        topic_month = (
            MONTH_NAMES.index(month.capitalize()) + 1
            if month.capitalize() in MONTH_NAMES
            else None
        )
        topic_year = int(year) if year.isdigit() else None
        ran_on = actual_start.split()[0]

        for reading in readings:
            if (reading.month, reading.year) == (topic_month, topic_year):
                return month, year, "", reading

        if topic_year is None:
            for reading in readings:
                if reading.month == topic_month:
                    return month, str(reading.year), (
                        f"Topic has no year - used {reading.year} from the "
                        f"session date ({ran_on})."
                    ), reading

        session_date = readings[0]
        corrected_month = MONTH_NAMES[session_date.month - 1]

        if topic_month is None:
            note = (
                f"Topic names no month - used {corrected_month} "
                f"{session_date.year} from the session date ({ran_on})."
            )
        else:
            note = (
                f"Topic says {month} {year}".rstrip()
                + f", but the session ran on {ran_on} - counted under "
                f"{corrected_month} {session_date.year}."
            )

        return corrected_month, str(session_date.year), note, session_date