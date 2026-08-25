"""
=========================================================
Learning Report Automation

Module:
    test_email_reconciliation.py

Purpose:
    Regression test for a real production failure: a Zoom
    report where every previously-unmatched attendee had
    already been resolved by an earlier stage (an approved
    ReconciliationLookup mapping) raised "Missing required
    column: email" instead of just having nothing left to do.
    See EmailReconciliation.reconcile()'s docstring/comments
    for the root cause.

Version:
    v1.0.0

Author:
    Krishna Sharma
=========================================================
"""

import pandas as pd

from lr.reconciliation.email_reconciliation import EmailReconciliation


def _participant_df():
    return pd.DataFrame({
        "email": ["someone@example.com"],
        "participant_name": ["Someone"],
        "company": ["Example Co"],
    })


def test_reconcile_handles_columnless_empty_unmatched_df():
    # This is exactly what upstream reconciliation stages hand
    # over when every row got resolved already: pd.DataFrame([])
    # on an empty list of remaining records, which has NO
    # columns at all - not just no rows.
    unmatched_df = pd.DataFrame([])

    suggestions_df, remaining_df, stats = EmailReconciliation.reconcile(
        unmatched_df, _participant_df()
    )

    assert suggestions_df.empty
    assert remaining_df.empty
    assert stats == {
        "total_unmatched": 0,
        "suggestions_found": 0,
        "still_unmatched": 0,
    }


def test_reconcile_still_validates_missing_email_column_with_real_rows():
    # The column check must still fire for an actual, non-empty
    # frame that's genuinely missing the email column - only the
    # "nothing left to do" case should be exempt.
    unmatched_df = pd.DataFrame({"not_email": ["x@example.com"]})

    try:
        EmailReconciliation.reconcile(unmatched_df, _participant_df())
        assert False, "expected ValueError"
    except ValueError as exc:
        assert "email" in str(exc)
