"""
=========================================================
Learning Report Automation

Module:
    duplicate_handler.py

Purpose:
    Aggregates multiple Zoom attendance records for
    the same participant into a single attendance record.

    Rows for the same email are added together - leaving and
    rejoining is real attendance. The one exception is the same
    connection reported twice: two rows that started AND ended
    within the same minute of each other (one person on two devices
    at once, e.g. 11:14:14-12:41:07 and 11:14:20-12:41:07). Only
    the longer of those is counted. Partial overlaps are still
    added, as agreed on 2026-10-13.

Version:
    v1.4.0

Author:
    Krishna Sharma
=========================================================
"""

from typing import Dict, Tuple

import pandas as pd

from config.schema import ZOOM_COLUMNS

SAME_CONNECTION_SECONDS = 60

_TIME_FORMATS = (
    "%d/%m/%Y %I:%M:%S %p",   # Zoom: 30/06/2026 02:30:11 PM
    "%d-%m-%Y %H:%M",         # Zoom re-saved by Excel: 15-06-2026 14:30
    "%d/%m/%Y %H:%M",
    "%d-%m-%Y %H:%M:%S",
)


def _parse_time(value):

    if value is None or (isinstance(value, float) and pd.isna(value)):
        return None

    text = str(value).strip()

    if not text:
        return None

    for fmt in _TIME_FORMATS:
        try:
            return pd.to_datetime(text, format=fmt)
        except (ValueError, TypeError):
            continue

    parsed = pd.to_datetime(text, errors="coerce", utc="T" in text)

    if pd.isna(parsed):
        return None

    return parsed.tz_convert(None) if parsed.tzinfo is not None else parsed


class DuplicateHandler:
    """
    Handles duplicate attendance entries.
    """

    @staticmethod
    def drop_same_connection_copies(
        attendance_df: pd.DataFrame
    ) -> Tuple[pd.DataFrame, int]:
        """
        Removes the shorter row of every pair for the same email
        whose join and leave times are both within
        SAME_CONNECTION_SECONDS of each other and which run at the
        same time (a back-to-back reconnect is kept). Rows without readable
        times (e.g. LMS, which has none) are never removed.
        """

        join_column = ZOOM_COLUMNS["join_time"]
        leave_column = ZOOM_COLUMNS["leave_time"]

        if (
            attendance_df.empty
            or join_column not in attendance_df.columns
            or leave_column not in attendance_df.columns
        ):
            return attendance_df, 0

        email_column = ZOOM_COLUMNS["email"]
        minutes_column = ZOOM_COLUMNS["minutes"]

        starts = attendance_df[join_column].map(_parse_time)
        ends = attendance_df[leave_column].map(_parse_time)

        dropped = set()

        for _, group in attendance_df.groupby(email_column):

            kept = []

            for index in group.index:

                start, end = starts[index], ends[index]

                if start is None or end is None:
                    continue

                # Close times alone aren't enough: a quick reconnect
                # (14:41-14:42 then 14:42-14:43) is one session after
                # the other, not two devices, so the rows must also
                # run at the same time.
                twin = next(
                    (
                        other for other in kept
                        if abs((start - starts[other]).total_seconds()) <= SAME_CONNECTION_SECONDS
                        and abs((end - ends[other]).total_seconds()) <= SAME_CONNECTION_SECONDS
                        and (
                            (start, end) == (starts[other], ends[other])
                            or min(end, ends[other]) > max(start, starts[other])
                        )
                    ),
                    None,
                )

                if twin is None:
                    kept.append(index)
                elif attendance_df.at[index, minutes_column] > attendance_df.at[twin, minutes_column]:
                    dropped.add(twin)
                    kept[kept.index(twin)] = index
                else:
                    dropped.add(index)

        return attendance_df.drop(index=list(dropped)), len(dropped)

    @staticmethod
    def aggregate(
        attendance_df: pd.DataFrame
    ) -> Tuple[pd.DataFrame, Dict]:

        email_column = ZOOM_COLUMNS["email"]
        minutes_column = ZOOM_COLUMNS["minutes"]
        name_column = ZOOM_COLUMNS["name"]

        raw_records = len(attendance_df)

        attendance_df, same_connection_copies = (
            DuplicateHandler.drop_same_connection_copies(attendance_df)
        )

        aggregated_df = (

            attendance_df

            .groupby(email_column, as_index=False)

            .agg({

                minutes_column: "sum",

                # A participant's display name can vary slightly
                # across duplicate join records (e.g. one entry
                # via a co-host's renamed session); the first
                # occurrence is kept since it's only used for
                # downstream name-based reconciliation, not
                # identity matching.
                name_column: "first"

            })

        )

        unique_participants = len(aggregated_df)

        duplicate_records = raw_records - unique_participants

        stats = {

            "raw_records": raw_records,

            "unique_participants": unique_participants,

            "duplicate_records": duplicate_records,

            "same_connection_copies": same_connection_copies

        }

        return aggregated_df, stats
