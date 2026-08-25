"""
=========================================================
Learning Report Automation

Module:
    test_write_path.py

Purpose:
    Regression test for a real production gap:
    ReportingCycle.output_filename was only ever set once, by
    the one-time historical backfill - the live pipeline never
    kept it in sync, so a genuinely new cycle (never backfilled)
    would silently 404 on /reporting-cycles/{id}/download even
    though LearningReport.generate() had written a real file.
    See write_path.set_reporting_cycle_output_filename()'s
    docstring for the full root cause.

Version:
    v1.0.0

Author:
    Krishna Sharma
=========================================================
"""

from lr.db.session import get_session
from lr.db.models import ReportingCycle
from lr.db import write_path


def test_set_reporting_cycle_output_filename_persists_and_is_idempotent():
    session = get_session()

    cycle = ReportingCycle(
        cohort="PytestCohort", phase="1", month="Pytest", year="2099"
    )
    session.add(cycle)
    session.commit()
    session.refresh(cycle)

    try:
        assert cycle.output_filename is None

        write_path.set_reporting_cycle_output_filename(
            session, cycle, "Learning_Report_CohortPytestCohort_Phase1_Pytest2099.xlsx"
        )
        assert (
            cycle.output_filename
            == "Learning_Report_CohortPytestCohort_Phase1_Pytest2099.xlsx"
        )

        # Re-reading from a fresh session proves it was actually
        # committed, not just set on the in-memory object.
        reloaded = get_session().get(ReportingCycle, cycle.id)
        assert (
            reloaded.output_filename
            == "Learning_Report_CohortPytestCohort_Phase1_Pytest2099.xlsx"
        )

        # Calling again with the same value is a no-op, not an
        # error - a report gets "generated" once per technology
        # added to the same cycle, so this runs many times per
        # cycle.
        write_path.set_reporting_cycle_output_filename(
            session, cycle, "Learning_Report_CohortPytestCohort_Phase1_Pytest2099.xlsx"
        )
        assert (
            cycle.output_filename
            == "Learning_Report_CohortPytestCohort_Phase1_Pytest2099.xlsx"
        )

    finally:
        session.query(ReportingCycle).filter_by(id=cycle.id).delete()
        session.commit()
        session.close()
