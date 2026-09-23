"""
=========================================================
Learning Report Automation

Module:
    lr/api/schemas/deep_mentoring.py

Purpose:
    Response schema for Deep Mentoring Phase 2's attendance-upload
    endpoint (lr/api/routers/deep_mentoring.py).

Version:
    v1.0.0

Author:
    Krishna Sharma
=========================================================
"""

from pydantic import BaseModel


class DeepMentoringAttendanceImportOut(BaseModel):

    session_id: int
    session_created: bool
    present: int
    attendance_created: int
    attendance_updated: int
    review_created: int
    review_existing: int
    warnings: list[str]
