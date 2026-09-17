"""
=========================================================
Learning Report Automation

Module:
    teams_parser.py

Purpose:
    Normalizes one Microsoft Graph attendance report
    (lr/graph/client.py's get_attendance_report()) into the exact
    DataFrame shape ZoomParser.load() already produces - same column
    names (ZOOM_COLUMNS), same cleaning (lowercased/stripped email,
    integer minutes), same dropped-empty-email behaviour. Nothing
    downstream reads a provider-neutral column name: AttendanceMapper,
    DuplicateHandler and NameReconciliation all key on the literal
    ZOOM_COLUMNS strings, so matching them exactly (not just
    "similarly") is what makes the rest of the reconciliation pipeline
    reusable unchanged (ARCHITECTURE_CONTRACT.md clause 13).

    An anonymous or external Teams join can have no resolvable email
    (identity.displayName only) - such rows are dropped, the same
    treatment ZoomParser gives a blank email, since nothing downstream
    can match an attendee with no address at all.

Version:
    v1.0.0

Author:
    Krishna Sharma
=========================================================
"""

import pandas as pd

from config.schema import ZOOM_COLUMNS


def _interval_bounds(record: dict) -> tuple[str | None, str | None]:
    """Earliest join / latest leave across a record's
    attendanceIntervals - Graph reports each continuous span
    separately (a participant who dropped and rejoined has more than
    one), where Zoom's export already gives one join/leave pair per
    row."""

    intervals = record.get("attendanceIntervals") or []
    if not intervals:
        return None, None

    joins = [i["joinDateTime"] for i in intervals if i.get("joinDateTime")]
    leaves = [i["leaveDateTime"] for i in intervals if i.get("leaveDateTime")]

    return (min(joins) if joins else None, max(leaves) if leaves else None)


class TeamsParser:
    """Reads one Graph attendanceReport (already fetched and stored by
    lr/api/services/graph_attendance_service.py)."""

    @staticmethod
    def load(raw_response: dict) -> pd.DataFrame:

        name_column = ZOOM_COLUMNS["name"]
        email_column = ZOOM_COLUMNS["email"]
        join_column = ZOOM_COLUMNS["join_time"]
        leave_column = ZOOM_COLUMNS["leave_time"]
        minutes_column = ZOOM_COLUMNS["minutes"]

        rows = []

        for record in raw_response.get("attendanceRecords") or []:

            email = str(record.get("emailAddress") or "").strip().lower()
            if not email:
                continue

            join_time, leave_time = _interval_bounds(record)

            rows.append({
                name_column: record.get("identity", {}).get("displayName", ""),
                email_column: email,
                join_column: join_time,
                leave_column: leave_time,
                minutes_column: round(
                    record.get("totalAttendanceInSeconds", 0) / 60
                ),
            })

        columns = [name_column, email_column, join_column, leave_column, minutes_column]
        df = pd.DataFrame(rows, columns=columns)
        df[minutes_column] = df[minutes_column].astype(int)

        return df.reset_index(drop=True)
