"""
=========================================================
Learning Report Automation

Module:
    test_slim_cache_invalidation.py

Purpose:
    ensure_slim_template() used to treat "a file exists at
    dest_path" as the entire cache-validity check - so a raw master
    template edit, or a fix to slim_template()'s own logic (like the
    2026-09 merge-shift fix), never invalidated an already-built
    cache. The committed data/master/Company_Layout_Template.slim.xlsx
    was proof: it kept the pre-fix, stray-merge layout for as long as
    it existed on disk, regardless of how many times slim_template()
    itself got fixed, because nothing ever told ensure_slim_template()
    the cache no longer matched what current code would produce.

    Covers the invalidation stamp itself (_slim_template_stamp()/
    _cached_stamp()): a changed source rebuilds, a changed
    _SLIM_TEMPLATE_FORMAT_VERSION rebuilds, an unchanged source is
    left alone (no wasted rebuild), and - the one place this can't be
    checked at all - an existing cache with no source available to
    compare against (Render's situation) is trusted as-is rather than
    raising. Also directly regression-tests the COMMITTED cache file
    itself: it must already match what today's code would build,
    catching exactly the staleness this module exists to prevent
    before it ships again.

Usage:
    pytest tests/test_slim_cache_invalidation.py -v

Version:
    v1.0.0

Author:
    Krishna Sharma
=========================================================
"""

from pathlib import Path

import pytest
from openpyxl import Workbook, load_workbook

from config.settings import MASTER_DIR
from lr.exporters import snapshot_report
from lr.exporters.snapshot_report import _SCAFFOLD_ROW
from lr.reports.company_report import CompanyReport

REAL_TEMPLATE = MASTER_DIR / "Company_Layout_Template.xlsx"
REAL_SLIM_TEMPLATE = MASTER_DIR / "Company_Layout_Template.slim.xlsx"


def merge_structure_problems(workbook) -> list[str]:
    """
    Structural check on an already-slimmed workbook that needs no
    raw template to compare against - unlike
    test_the_committed_slim_template_is_not_stale below, this can run
    anywhere the committed slim file itself is checked out (every CI
    run, every cloud session). For every valid company sheet: Grand
    Total and the row directly after it (the disclaimer area) are
    both merged, nothing is merged at any row below that, and nothing
    is merged over the participant area (the scaffold row up to, but
    not including, Grand Total). Returns one problem string per
    violation, empty if clean.
    """

    problems = []

    for worksheet in workbook.worksheets:

        if not CompanyReport.is_valid_company_sheet(worksheet):
            continue

        grand_total_row = CompanyReport.find_grand_total_row(worksheet)

        if grand_total_row is None:
            problems.append(f"{worksheet.title}: no Grand Total row found")
            continue

        merge_rows = {r.min_row for r in worksheet.merged_cells.ranges}
        disclaimer_row = grand_total_row + 1

        if disclaimer_row not in merge_rows:
            problems.append(
                f"{worksheet.title}: no merge directly after Grand Total "
                f"(row {disclaimer_row})"
            )

        stray_below = sorted(row for row in merge_rows if row > disclaimer_row)
        if stray_below:
            problems.append(
                f"{worksheet.title}: merge(s) below the disclaimer at "
                f"row(s) {stray_below}"
            )

        participant_area = set(range(_SCAFFOLD_ROW, grand_total_row))
        overlapping = sorted(merge_rows & participant_area)
        if overlapping:
            problems.append(
                f"{worksheet.title}: merge(s) overlap the participant "
                f"area at row(s) {overlapping}"
            )

    return problems


def test_the_committed_slim_template_has_no_stray_merges():
    """
    Regression test for the exact incident that prompted this whole
    module - runs with NO raw template needed, so it can't silently
    skip in CI or a cloud session the way
    test_the_committed_slim_template_is_not_stale must. Confirmed
    directly against the pre-rebuild committed file (git commit
    0b44e18, before this branch): it failed there (e.g. Bosch had a
    merge at row 230 in a sheet whose real height is 4) and passes
    against the rebuilt one.
    """

    workbook = load_workbook(REAL_SLIM_TEMPLATE)
    problems = merge_structure_problems(workbook)

    assert problems == [], "\n".join(problems)


def _tiny_template(path, marker="Full Name"):
    """A minimal valid company sheet - just enough for
    is_valid_company_sheet() to accept it - so these tests don't
    depend on the real (gitignored) template existing."""

    workbook = Workbook()
    worksheet = workbook.active
    worksheet.title = "SyntheticCo"
    headers = ["Sno", marker, "Email ID", "Organization Name", "Program Phase"]
    for col, header in enumerate(headers, start=1):
        worksheet.cell(row=1, column=col, value=header)
    worksheet.cell(row=3, column=1, value="Grand Total")
    workbook.save(path)


def test_a_missing_cache_is_built(tmp_path):
    source = tmp_path / "source.xlsx"
    dest = tmp_path / "dest.xlsx"
    _tiny_template(source)

    assert not dest.exists()
    snapshot_report.ensure_slim_template(source, dest)
    assert dest.exists()


def test_an_unchanged_source_is_not_rebuilt(tmp_path, monkeypatch):
    source = tmp_path / "source.xlsx"
    dest = tmp_path / "dest.xlsx"
    _tiny_template(source)

    snapshot_report.ensure_slim_template(source, dest)

    call_count = 0
    real_slim_template = snapshot_report.slim_template

    def _counting_slim_template(*args, **kwargs):
        nonlocal call_count
        call_count += 1
        return real_slim_template(*args, **kwargs)

    monkeypatch.setattr(snapshot_report, "slim_template", _counting_slim_template)

    snapshot_report.ensure_slim_template(source, dest)
    assert call_count == 0


def test_a_changed_source_invalidates_the_cache(tmp_path):
    source = tmp_path / "source.xlsx"
    dest = tmp_path / "dest.xlsx"
    _tiny_template(source, marker="Full Name")

    snapshot_report.ensure_slim_template(source, dest)
    stamp_before = load_workbook(dest, read_only=True).properties.keywords

    # A real edit to the master template - same shape, different
    # content, so its hash (and therefore the stamp) changes.
    _tiny_template(source, marker="Full  Name")  # double space - a real edit

    snapshot_report.ensure_slim_template(source, dest)
    stamp_after = load_workbook(dest, read_only=True).properties.keywords

    assert stamp_after != stamp_before


def test_a_bumped_format_version_invalidates_the_cache(tmp_path, monkeypatch):
    """
    Simulates shipping a slim_template()-logic fix: bumping
    _SLIM_TEMPLATE_FORMAT_VERSION must invalidate every existing
    cache built under the old version, even with the source
    template completely unchanged - exactly the 2026-09 situation
    this whole module exists to never repeat.
    """

    source = tmp_path / "source.xlsx"
    dest = tmp_path / "dest.xlsx"
    _tiny_template(source)

    snapshot_report.ensure_slim_template(source, dest)
    stamp_before = load_workbook(dest, read_only=True).properties.keywords

    monkeypatch.setattr(snapshot_report, "_SLIM_TEMPLATE_FORMAT_VERSION", 999)

    snapshot_report.ensure_slim_template(source, dest)
    stamp_after = load_workbook(dest, read_only=True).properties.keywords

    assert stamp_after != stamp_before
    assert "999" in stamp_after


def test_an_existing_cache_with_no_source_available_is_trusted_as_is(tmp_path):
    """
    Render's exact situation: the raw source template is never
    deployed there (see the .gitignore comment on the committed slim
    file) - only an already-built slim copy is. There is no way to
    detect staleness without the source to compare against, so an
    existing cache must be returned as-is, not raise, when the
    source simply doesn't exist.
    """

    source = tmp_path / "source_that_does_not_exist.xlsx"
    dest = tmp_path / "dest.xlsx"

    # Build dest from a DIFFERENT, real source first (simulating "the
    # cache was built locally, then deployed without the raw file").
    real_source = tmp_path / "real_source.xlsx"
    _tiny_template(real_source)
    snapshot_report.slim_template(real_source, dest)

    result = snapshot_report.ensure_slim_template(source, dest)

    assert result == dest
    assert dest.exists()


@pytest.mark.skipif(
    not REAL_TEMPLATE.exists(), reason="real master template not available locally"
)
def test_the_committed_slim_template_is_not_stale():
    """
    Regression test for the exact incident that prompted this whole
    module: data/master/Company_Layout_Template.slim.xlsx is
    committed to git (see its .gitignore exception) and reused by
    both main.py and reporting_cycle_service.py's Regenerate route -
    but nothing ever verified it was still what CURRENT code would
    build, so it kept the pre-2026-09-fix stray-merge layout for as
    long as it happened to exist. This fails the moment the master
    template or slim_template()'s logic changes again and nobody has
    rebuilt-and-recommitted the cached file yet - exactly the gap
    ensure_slim_template() now closes at runtime, made visible here
    at commit time too.
    """

    assert REAL_SLIM_TEMPLATE.exists(), (
        "data/master/Company_Layout_Template.slim.xlsx is missing - "
        "run ensure_slim_template() locally and commit the result."
    )

    committed_stamp = load_workbook(
        REAL_SLIM_TEMPLATE, read_only=True
    ).properties.keywords
    current_stamp = snapshot_report._slim_template_stamp(REAL_TEMPLATE)

    assert committed_stamp == current_stamp, (
        "The committed slim template is stale - it was built from a "
        "different master template and/or an older slim_template() "
        "version than what's on disk now. Rebuild it "
        "(snapshot_report.slim_template(REAL_TEMPLATE, "
        "REAL_SLIM_TEMPLATE)) and commit the result."
    )
