"""
=========================================================
Learning Report Automation

Module:
    zoom_parser.py

Purpose:
    Reads and cleans Zoom attendee reports.

Version:
    v1.2.0

Author:
    Krishna Sharma
=========================================================
"""

import csv
from pathlib import Path

import pandas as pd

from config.schema import ZOOM_COLUMNS


class ZoomParser:
    """
    Reads Zoom attendee reports.
    """

    REQUIRED_COLUMNS = list(ZOOM_COLUMNS.values())

    @staticmethod
    def load(file_path: Path) -> pd.DataFrame:
        """
        Reads a Zoom attendee report and returns a cleaned DataFrame.
        """

        # --------------------------------------------------
        # Locate the attendee section dynamically
        # --------------------------------------------------
        #
        # Zoom reports are ragged CSVs: the metadata banner
        # rows have 1-2 fields while the attendee table has
        # 10+, so pandas can't tokenize the whole file at
        # once (it infers width from line 1). Scan as plain
        # text instead, which tolerates ragged rows.

        attendee_index = None

        with open(
            file_path,
            mode="r",
            encoding="utf-8-sig",
            errors="replace",
            newline=""
        ) as handle:

            for index, row in enumerate(csv.reader(handle)):

                if any(
                    "attendee details" in str(cell).lower()
                    for cell in row
                ):

                    attendee_index = index
                    break

        if attendee_index is None:

            raise ValueError(
                "Could not locate 'Attendee Details' section."
            )

        header_row = attendee_index + 1

        # index_col=False: some exports have one trailing empty
        # field on data rows beyond the header. Without this,
        # pandas silently treats the first column as an index
        # whenever a data row has more fields than the header,
        # shifting every other column one position to the right.
        df = pd.read_csv(
            file_path,
            skiprows=header_row,
            index_col=False
        )

        # --------------------------------------------------
        # Keep only required columns
        # --------------------------------------------------

        missing = [
            column
            for column in ZoomParser.REQUIRED_COLUMNS
            if column not in df.columns
        ]

        if missing:

            raise ValueError(
                f"Missing required columns: {missing}"
            )

        df = df[ZoomParser.REQUIRED_COLUMNS].copy()

        # --------------------------------------------------
        # Clean Email
        # --------------------------------------------------

        email_column = ZOOM_COLUMNS["email"]

        df[email_column] = (
            df[email_column]
            .astype(str)
            .str.strip()
            .str.lower()
        )

        # Some exports put another section after the attendee table
        # with its own header ("User Name,Join Time,..."), and pandas
        # reads its rows as attendees - "is guest" and "yes" ended up
        # in the August 2026 review queue. A real attendee row always
        # has an email address.
        df = df[df[email_column].str.contains("@", regex=False)]

        # --------------------------------------------------
        # Minutes
        # --------------------------------------------------

        minute_column = ZOOM_COLUMNS["minutes"]

        df[minute_column] = pd.to_numeric(
            df[minute_column],
            errors="coerce"
        ).fillna(0)

        df[minute_column] = (
            df[minute_column]
            .astype(int)
        )

        return df.reset_index(drop=True)