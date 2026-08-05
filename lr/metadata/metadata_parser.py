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

            actual_start=metadata.get("Actual Start Time", ""),

            duration=duration,

        )