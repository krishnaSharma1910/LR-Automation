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
    (identity.displayName only). load() drops those rows, the same
    treatment ZoomParser gives a blank email, since nothing in the
    email-keyed pipeline can match them. records() keeps them, with
    their Teams identity and tenant, for
    lr/api/services/teams_attendance_service.py, which queues them for
    review and tells Foundation staff apart by tenant.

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


COLUMNS = [
    ZOOM_COLUMNS["name"],
    ZOOM_COLUMNS["email"],
    ZOOM_COLUMNS["join_time"],
    ZOOM_COLUMNS["leave_time"],
    ZOOM_COLUMNS["minutes"],
]


class TeamsParser:
    """Reads one Graph attendanceReport (already fetched and stored by
    lr/api/services/graph_attendance_service.py)."""

    @staticmethod
    def records(raw_response: dict) -> list[dict]:
        """Every attendance record, email or not: email ("" when
        none), name, identity_id, tenant_id, join, leave, minutes."""

        out = []

        for record in raw_response.get("attendanceRecords") or []:

            identity = record.get("identity") or {}
            join_time, leave_time = _interval_bounds(record)

            out.append({
                "email": str(record.get("emailAddress") or "").strip().lower(),
                "name": identity.get("displayName") or "",
                "identity_id": str(identity.get("id") or "").strip(),
                "tenant_id": str(identity.get("tenantId") or "").strip().lower(),
                "join": join_time,
                "leave": leave_time,
                "minutes": round((record.get("totalAttendanceInSeconds") or 0) / 60),
            })

        return out

    @staticmethod
    def frame(records: list[dict]) -> pd.DataFrame:
        """records() rows that have an email, in ZoomParser.load()'s
        shape."""

        df = pd.DataFrame(
            [
                {
                    ZOOM_COLUMNS["name"]: record["name"],
                    ZOOM_COLUMNS["email"]: record["email"],
                    ZOOM_COLUMNS["join_time"]: record["join"],
                    ZOOM_COLUMNS["leave_time"]: record["leave"],
                    ZOOM_COLUMNS["minutes"]: record["minutes"],
                }
                for record in records
                if record["email"]
            ],
            columns=COLUMNS,
        )
        df[ZOOM_COLUMNS["minutes"]] = df[ZOOM_COLUMNS["minutes"]].astype(int)

        return df.reset_index(drop=True)

    @staticmethod
    def load(raw_response: dict) -> pd.DataFrame:

        return TeamsParser.frame(TeamsParser.records(raw_response))
