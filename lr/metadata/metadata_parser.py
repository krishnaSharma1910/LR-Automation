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

        technology = "Unknown"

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

        actual_start = metadata.get("Actual Start Time", "")

        month, year, month_note = MetadataParser._reconcile_month(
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

        )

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

        Returns (month, year, note) - note is empty when nothing
        was changed, including when the date can't be read.
        """

        match = re.match(r"\s*(\d{1,2})/(\d{1,2})/(\d{4})", actual_start)

        if not match:
            return month, year, ""

        first, second, start_year = (int(part) for part in match.groups())

        readings = [
            (m, start_year) for m in (second, first) if 1 <= m <= 12
        ]

        if not readings:
            return month, year, ""

        topic_month = (
            MONTH_NAMES.index(month.capitalize()) + 1
            if month.capitalize() in MONTH_NAMES
            else None
        )
        topic_year = int(year) if year.isdigit() else None

        if any(
            reading == (topic_month, topic_year) for reading in readings
        ):
            return month, year, ""

        # Day-first, as every export seen so far is.
        start_month, start_year = readings[0]
        corrected_month = MONTH_NAMES[start_month - 1]

        note = (
            f"Topic says {month or 'no month'} {year}".rstrip()
            + f", but the session ran on {actual_start.split()[0]} - "
            f"counted under {corrected_month} {start_year}."
        )

        return corrected_month, str(start_year), note