"""
=========================================================
Learning Report Automation

Module:
    snapshot_report.py

Purpose:
    Generation and Regenerate, rebuilt on top of a reporting
    cycle's frozen ReportingCycleParticipant snapshot instead of
    Company_Layout_Template.xlsx's pre-baked participant rows.
    See ROSTER_SNAPSHOTS.md Phases 2 and 3.

    Wired into the live pipeline as of Phase 5 cutover
    (main.py:run_reconciliation_and_report). Nothing in this
    module touches data/master/Company_Layout_Template.xlsx or
    data/output/* directly - callers choose the paths (main.py
    points at the real, lazily-built slim template; every test
    here points at throwaway locations instead).

    generate_from_snapshot() deliberately does NOT call
    capture_snapshot() itself - capturing is the CALLER's
    decision, made once, at the point a cycle is first resolved
    (see main.py's is_new_cycle gate). A cycle with zero snapshot
    rows here is read as "this cycle has none, by design" (a
    grandfathered pre-feature cycle) rather than "capture one now"
    - baking that decision into generation itself would have no
    way to tell those two situations apart.

    generate_from_snapshot() reuses
    LearningReport.apply_attendance_updates() completely
    unchanged - the same per-technology dataframe-driven update
    logic the live pipeline already uses - so the only new
    behavior here is WHERE a worksheet's roster rows come from,
    never how attendance values get decided or written.

    regenerate_cycle() is a different shape by necessity: it has
    no dataframes to work from (no original files are read), so
    it writes directly from stored AttendanceRecord rows instead
    of going through the lookup-table/dataframe machinery that
    only exists to serve a fresh file's data - see its own
    docstring.

Version:
    v1.0.0

Author:
    Krishna Sharma
=========================================================
"""

import hashlib
import os
import uuid
from copy import copy
from pathlib import Path
from shutil import copy2

from openpyxl import load_workbook
from sqlalchemy import select
from sqlalchemy.orm import Session

from lr.core.logger import Logger
from lr.db.models import (
    AttendanceRecord,
    Company,
    ReportingCycle,
    ReportingCycleParticipant,
    Technology,
)
from lr.db.roster_snapshot import SnapshotInvalidatedError, get_current_snapshot_rows
from lr.exporters.cohort_hours import apply_cohort_hours
from lr.exporters.excel_safety import write_cell
from lr.exporters.excel_styles import CORRECTED_FILL, REVIEW_FILL
from lr.exporters.learning_report import LearningReport
from lr.reports.company_report import CompanyReport
from lr.reports.session_columns import session_dates, write_technology_sessions

# The row immediately under the header - kept blank as a style
# scaffold when a sheet is slimmed (see slim_template()), and
# reused as the FIRST participant's row when roster rows are
# written (see write_roster_rows()). Never itself a data row in
# the master template.
_SCAFFOLD_ROW = 2

# Bump this by hand whenever slim_template()'s own logic changes in
# a way that changes what it produces (the 2026-09 merge-shift fix
# is exactly such a change - a slim template built by the code
# before it is quietly wrong forever after, no matter how many times
# the function itself gets fixed, unless someone remembers to delete
# and rebuild the cached file too). ensure_slim_template() embeds
# this alongside a hash of the raw source template in every slim
# file it builds (see _slim_template_stamp()) and rebuilds whenever
# either one no longer matches - a stale cache stops being something
# a human has to remember to notice.
_SLIM_TEMPLATE_FORMAT_VERSION = 1


def _slim_template_stamp(source_path) -> str:
    """
    Identifies exactly what a cached slim template was built FROM:
    the raw source's own content (it carries no reliable version
    marker of its own, so its bytes are hashed directly) plus
    _SLIM_TEMPLATE_FORMAT_VERSION. Embedded into every slim file
    slim_template() writes (see its properties.keywords assignment)
    and compared against on every ensure_slim_template() call - see
    that function's docstring for the one place (Render) this
    comparison can't happen and why that's fine.
    """

    digest = hashlib.sha256(Path(source_path).read_bytes()).hexdigest()
    return f"slim-cache-v{_SLIM_TEMPLATE_FORMAT_VERSION}:{digest}"


def _cached_stamp(dest_path) -> str | None:
    """The stamp embedded in an existing cached slim file, or None if
    it can't be read - either a corrupt/unreadable file, or a cache
    built before this stamping existed (both are treated identically
    by ensure_slim_template(): a plain string never equals None, so
    either one is correctly seen as not matching the current stamp
    once a real source is available to rebuild from)."""

    try:
        return load_workbook(dest_path, read_only=True).properties.keywords
    except Exception:
        return None


def _unmerge_ranges_from(worksheet, boundary_row: int) -> list:
    """openpyxl's insert_rows()/delete_rows() do not shift merged-cell
    ranges - a label's merge (e.g. Grand Total's A12:D12) stays
    anchored at its OLD row after delete_rows()/insert_rows() moves
    the label text to a new row, leaving the new row unmerged (and,
    if some OTHER row's data ends up on the old row instead, that
    row's cells silently hidden underneath the stranded merge - the
    2026-09 review's finding, one row below Grand Total).

    Generic version: captures EVERY merged range whose top row is at
    or below `boundary_row` - not just Grand Total's own - so a
    template can carry any number of merges below the row being
    shifted (a disclaimer, a signature line, ...) and every one of
    them moves with it. A range entirely above `boundary_row` is
    left untouched - insert_rows()/delete_rows() only affect rows
    from `boundary_row` down, and unmerging something above it would
    just be undoing formatting the shift never touched.

    Call this BEFORE the row operation, while each merge's cells
    still exist at their real position - unmerge_cells() touches
    those cells directly and raises if they've already been
    shifted/deleted by delete_rows()/insert_rows() first. Returns the
    captured (min_row, max_row, min_col, max_col) spans, to be passed
    to _remerge_ranges_shifted() afterward - an empty list if there
    was nothing at or below `boundary_row` to begin with.
    """

    spans = [
        (
            merged_range.min_row,
            merged_range.max_row,
            merged_range.min_col,
            merged_range.max_col,
        )
        for merged_range in list(worksheet.merged_cells.ranges)
        if merged_range.min_row >= boundary_row
    ]

    for min_row, max_row, min_col, max_col in spans:
        worksheet.unmerge_cells(
            start_row=min_row, start_column=min_col,
            end_row=max_row, end_column=max_col,
        )

    return spans


def _remerge_ranges_shifted(worksheet, spans: list, shift: int) -> None:
    """Companion to _unmerge_ranges_from() - re-merges every captured
    span at its row plus `shift` (positive after an insert, negative
    after a delete). No-op for an empty list. Every span passed here
    is expected to still exist after the shift - the two call sites
    below only ever hand this ranges that sit entirely at or after
    the row operation's boundary, never ranges the operation deleted
    outright."""

    for min_row, max_row, min_col, max_col in spans:
        worksheet.merge_cells(
            start_row=min_row + shift, start_column=min_col,
            end_row=max_row + shift, end_column=max_col,
        )


def slim_template(source_path, dest_path) -> None:
    """
    Writes a layout-only copy of a company-layout workbook to
    dest_path: every sheet's existing participant rows are
    removed except the first, which is kept (blanked, styling
    intact) purely as a formatting scaffold for
    write_roster_rows() to copy from later. Header row, Grand
    Total row, and anything after it (e.g. the disclaimer row)
    are untouched.

    NEVER modifies source_path - copies first, edits the copy.
    Safe to point dest_path anywhere; the real
    Company_Layout_Template.xlsx is only ever a valid source_path
    here, never a dest_path - Phase 5 cutover points the live
    pipeline at a NEW file (Company_Layout_Template.slim.xlsx)
    produced from it, rather than overwriting the original in
    place. The original has no version history at all (data/ is
    entirely gitignored), so destructively editing it would be
    unrecoverable if anything about this feature turned out to be
    wrong; keeping it untouched costs nothing and is a free
    rollback path (point the pipeline back at the original file).

    Blanking the scaffold row does NOT use `cell.value = None`
    (equally, not `= ""`) - confirmed empirically to corrupt this
    workbook on save: clearing a cell that held a shared string
    leaves a residual, now-empty Cell object in place, and openpyxl's
    shared-strings-table compaction on save can then write a WRONG,
    unrelated string into that cell - observed directly (a blanked
    scaffold cell came back after save/reload holding a different
    company's employee email; setting a NEW or already-existing
    non-empty string round-trips correctly, only clearing to
    empty/None triggers it). Confirmed not specific to delete_rows()
    either - it reproduces from blanking alone, even with delete_rows
    never called. The fix below removes the Cell object from the
    worksheet's internal store entirely (not just its value) and
    recreates it fresh at the same position - `del`, not assign -
    which does not trigger the corrupt compaction path, then
    reapplies the ORIGINAL cell's captured style (font/fill/border/
    alignment/number_format), since deleting the cell object loses
    that too if not restored by hand.
    """

    source_path = Path(source_path)
    dest_path = Path(dest_path)

    copy2(source_path, dest_path)

    workbook = load_workbook(dest_path)

    for worksheet in workbook.worksheets:

        if not CompanyReport.is_valid_company_sheet(worksheet):
            continue

        grand_total_row = CompanyReport.find_grand_total_row(worksheet)

        if grand_total_row is None or grand_total_row <= _SCAFFOLD_ROW:
            # No data rows to slim down - already layout-only, or an
            # unexpected shape this function isn't meant to touch.
            continue

        if grand_total_row > _SCAFFOLD_ROW + 1:
            deletion_start = _SCAFFOLD_ROW + 1
            deleted_count = grand_total_row - deletion_start

            # Capture from the deletion's FIRST row, not from
            # grand_total_row - a baked-in data row about to be
            # deleted could in principle carry its own merge (e.g. a
            # per-row note), and delete_rows() leaves a merge's
            # definition exactly where it was even when the rows it
            # covered no longer exist - it does NOT quietly drop it.
            # Confirmed directly: without this, a merge inside the
            # deleted block survived delete_rows() unmerged-from and
            # unshifted, and ended up squatting on whatever new
            # content the next slimming step placed at that same row
            # number - the identical stray-merge bug this whole fix
            # is for, just from the other row-operation.
            merge_spans = _unmerge_ranges_from(worksheet, deletion_start)
            worksheet.delete_rows(deletion_start, deleted_count)

            # Only spans that started AT OR AFTER grand_total_row
            # survive the deletion and get shifted up. Anything that
            # started strictly inside [deletion_start, grand_total_row)
            # was one of the rows just deleted - there is nothing
            # left to re-merge, so it's dropped rather than
            # re-created at a row it never belonged to.
            surviving_spans = [
                span for span in merge_spans if span[0] >= grand_total_row
            ]
            _remerge_ranges_shifted(worksheet, surviving_spans, -deleted_count)

        for column in range(1, worksheet.max_column + 1):
            original_style = worksheet.cell(
                row=_SCAFFOLD_ROW, column=column
            )._style
            del worksheet._cells[(_SCAFFOLD_ROW, column)]
            worksheet.cell(row=_SCAFFOLD_ROW, column=column)._style = original_style

    # Stamped BEFORE save so the file on disk always carries what it
    # was actually built from - see _slim_template_stamp().
    workbook.properties.keywords = _slim_template_stamp(source_path)
    workbook.save(dest_path)

    Logger.success(f"Slimmed layout template written to {dest_path.name}")


def ensure_slim_template(source_path, dest_path) -> Path:
    """
    Builds dest_path via slim_template() once, lazily, if it doesn't
    already exist - idempotent and cheap to call before every report
    generation. Also rebuilds it if the cached file is stale: its
    embedded stamp (see _slim_template_stamp()) no longer matches
    the CURRENT raw source's content plus _SLIM_TEMPLATE_FORMAT_
    VERSION - so editing the master template, or shipping a fix to
    slim_template() itself (like the 2026-09 merge-shift fix), no
    longer needs a human to remember to delete the old cache by hand.

    Staleness can only be checked when source_path actually exists
    to compare against. It never does on Render - see the .gitignore
    comment on data/master/Company_Layout_Template.slim.xlsx: only
    the already-built slim copy is committed and deployed there, by
    design, because the real (PII-bearing) raw template never is.
    So an existing dest_path with no source_path to check it against
    is always trusted as-is, exactly as before this staleness check
    existed - there is no way to detect a stale cache without the
    thing it was supposed to be built from, and nothing here can
    rebuild it there either way. Fixing a stale cache still means:
    rebuild it somewhere the raw source exists (locally - see
    test_slim_cache_invalidation.py's test on the committed file
    itself), then commit the new slim file, same as always - this
    only makes that automatic and self-detecting in the one place
    (local dev) it structurally can be.
    """

    source_path = Path(source_path)
    dest_path = Path(dest_path)

    if not dest_path.exists():
        slim_template(source_path, dest_path)
        return dest_path

    if source_path.exists():
        if _cached_stamp(dest_path) != _slim_template_stamp(source_path):
            slim_template(source_path, dest_path)

    return dest_path


def _copy_row_style(worksheet, source_row: int, dest_row: int) -> None:

    for column in range(1, worksheet.max_column + 1):

        source_cell = worksheet.cell(row=source_row, column=column)
        dest_cell = worksheet.cell(row=dest_row, column=column)

        dest_cell.font = copy(source_cell.font)
        dest_cell.fill = copy(source_cell.fill)
        dest_cell.border = copy(source_cell.border)
        dest_cell.alignment = copy(source_cell.alignment)
        dest_cell.number_format = source_cell.number_format


def write_roster_rows(worksheet, participants: list) -> None:
    """
    Writes one row per participant (each needs .name, .email,
    .company_name, .program_phase - a ReportingCycleParticipant
    satisfies this) into a slimmed worksheet's scaffold row plus
    as many freshly-inserted, identically-styled rows as needed,
    all placed before the Grand Total row.

    Idempotent, same as capture_snapshot(): if this worksheet
    already has participant rows (i.e. get_participant_rows()
    returns anything), this is a no-op - roster rows are written
    once per cycle's worksheet, exactly like the snapshot itself
    is captured once per cycle. participants=[] is also a no-op;
    the scaffold row simply stays blank, which
    CompanyReport.calculate_totals() already handles correctly
    (it returns early when there are no participant rows).

    Rows are written in the order `participants` is given, NOT
    re-sorted here. This used to sort alphabetically by name -
    removed because it silently discarded whatever order the
    caller (get_current_snapshot_rows(), ordered by
    Participant.roster_order) had already established, which is
    exactly the bug that made September's row order come out
    different from August's despite the caller-side fix. Ordering
    is entirely the caller's responsibility now.
    """

    column_map = CompanyReport.get_column_mapping(worksheet)

    if CompanyReport.get_participant_rows(worksheet, column_map):
        return

    if not participants:
        return

    grand_total_row = CompanyReport.find_grand_total_row(worksheet)

    if grand_total_row is None:
        raise ValueError(
            f"No Grand Total row found on worksheet '{worksheet.title}' - "
            f"can't safely place roster rows above it."
        )

    extra_rows_needed = len(participants) - 1

    if extra_rows_needed > 0:

        # Boundary is the insertion row itself: Grand Total's own
        # merge AND every merge below it (e.g. the disclaimer row) -
        # ANY merge that starts at or below where rows are about to
        # be inserted - moves down by the same amount. This used to
        # only capture Grand Total's own merge, leaving a merge on
        # the very next row (the real template's disclaimer)
        # stranded at its old row number once enough participants
        # were inserted to reach it - hiding that row's other
        # values underneath the stray merge (2026-09 review finding).
        merge_spans = _unmerge_ranges_from(worksheet, _SCAFFOLD_ROW + 1)
        worksheet.insert_rows(_SCAFFOLD_ROW + 1, amount=extra_rows_needed)
        _remerge_ranges_shifted(worksheet, merge_spans, extra_rows_needed)

        for offset in range(extra_rows_needed):
            _copy_row_style(
                worksheet, _SCAFFOLD_ROW, _SCAFFOLD_ROW + 1 + offset
            )

    sno_column = column_map["sno"]
    name_column = column_map["full name"]
    email_column = column_map["email id"]
    org_column = column_map["organization name"]
    phase_column = column_map["program phase"]

    for index, participant in enumerate(participants):

        row_number = _SCAFFOLD_ROW + index

        # Name, email, company and phase come from the roster, i.e.
        # from people - written as text so one starting with "="
        # can never become a formula (see lr/exporters/excel_safety.py).
        write_cell(worksheet, row_number, sno_column, index + 1)
        write_cell(worksheet, row_number, name_column, participant.name)
        write_cell(worksheet, row_number, email_column, participant.email)
        write_cell(worksheet, row_number, org_column, participant.company_name)
        write_cell(worksheet, row_number, phase_column, participant.program_phase)


def _worksheet_names_by_company_id(session: Session) -> dict:

    return {
        company.id: company.worksheet_name
        for company in session.execute(select(Company)).scalars()
    }


def _write_snapshot_roster(
    workbook, session: Session, snapshot_rows: list
) -> None:
    """
    Groups a cycle's snapshot rows by worksheet and writes each
    group in, worksheet by worksheet. Shared by
    generate_from_snapshot() and regenerate_cycle().
    """

    worksheet_names = _worksheet_names_by_company_id(session)

    by_worksheet: dict[str, list] = {}

    for row in snapshot_rows:

        sheet_name = worksheet_names.get(row.company_id)

        if sheet_name is None or sheet_name not in workbook.sheetnames:
            continue

        by_worksheet.setdefault(sheet_name, []).append(row)

    for sheet_name, rows in by_worksheet.items():
        write_roster_rows(workbook[sheet_name], rows)


def generate_from_snapshot(
    session: Session,
    reporting_cycle_id: int,
    slim_template_path,
    output_path,
    final_attendance_df,
    review_candidates_df,
    ignored_df,
    suggestions_df,
    technology,
    technology_row=None,
):
    """
    The roster-snapshot generation path - as of Phase 5 cutover,
    this is what the live pipeline actually calls (the pre-
    snapshot LearningReport.generate() it replaced has been
    deleted; see git history / ROSTER_SNAPSHOTS.md if it's ever
    needed as a reference). Identical accumulate-across-runs
    behavior to what that old function had (the template is only
    copied the first time output_path doesn't exist yet; later
    calls open and add to it), and identical attendance-writing
    behavior (apply_attendance_updates(), completely unchanged).
    The only difference is where a worksheet's roster rows come
    from - the cycle's frozen snapshot, written once, rather than
    rows already baked into the template.

    Reads whatever the CURRENT snapshot is via get_current_snapshot_
    rows() - does NOT call capture_snapshot() itself (see module
    docstring for why). Raises SnapshotInvalidatedError immediately,
    before touching any file, if an admin has reset this cycle's
    snapshot and a replacement hasn't been captured yet - this is
    NOT the same as an empty snapshot. An empty snapshot (status
    "none") is not treated as an error: it means either a
    grandfathered cycle that must never get one, or a caller that
    deliberately hasn't captured one yet - either way,
    write_roster_rows() ends up a no-op per company and generation
    proceeds against whatever rows the worksheet already has (its
    own template's, if any).

    technology_row (the Technology this file is for), when given,
    turns on session handling: if that technology has more than one
    session stored for this cycle, every one of its numbered columns
    ("Cyber Security 1", "Cyber Security 2") is rebuilt from the
    database (session_columns.write_technology_sessions()) instead of
    writing this file's lookups into a single column. The caller must
    have written this file's AttendanceRecords first.
    """

    cycle = session.get(ReportingCycle, reporting_cycle_id)

    if cycle is not None and cycle.snapshot_status == "invalidated":
        raise SnapshotInvalidatedError(
            f"Reporting cycle {reporting_cycle_id}'s snapshot was reset and "
            f"has not been replaced yet - capture a replacement before "
            f"generating this cycle's report again."
        )

    snapshot_rows = get_current_snapshot_rows(session, reporting_cycle_id)

    output_path = Path(output_path)

    try:

        if output_path.exists():

            Logger.info(
                f"Existing report found - adding to {output_path.name}"
            )

        else:

            copy2(slim_template_path, output_path)

        workbook = load_workbook(output_path)

    except PermissionError:

        raise PermissionError(
            f"Cannot open '{output_path.name}' - it looks like the "
            f"file is open in Excel (or another program). Please "
            f"close it and run this again."
        )

    _write_snapshot_roster(workbook, session, snapshot_rows)

    if technology_row is not None and len(
        session_dates(session, reporting_cycle_id, technology_row.id)
    ) > 1:

        cells = write_technology_sessions(
            workbook, session, reporting_cycle_id, technology_row
        )
        Logger.info(
            f"{technology}: more than one session this month - rebuilt its "
            f"session columns from the database ({cells} cells)"
        )
        processed_companies, skipped_companies = [], []

    else:

        processed_companies, skipped_companies = (
            LearningReport.apply_attendance_updates(
                workbook,
                final_attendance_df,
                review_candidates_df,
                ignored_df,
                suggestions_df,
                technology,
            )
        )

    apply_cohort_hours(workbook, session, reporting_cycle_id)

    try:

        workbook.save(output_path)

    except PermissionError:

        raise PermissionError(
            f"Cannot save '{output_path.name}' - it looks like the "
            f"file is open in Excel (or another program). Please "
            f"close it and run this again."
        )

    Logger.info(f"Processed companies ({len(processed_companies)}):")
    for company, sheet_name in processed_companies:
        Logger.info(f"  - {company} -> {sheet_name}")

    Logger.warning(f"Skipped companies ({len(skipped_companies)}):")
    for company, reason in skipped_companies:
        Logger.warning(f"  - {company}: {reason}")

    return processed_companies, skipped_companies


def regenerate_cycle(
    session: Session,
    reporting_cycle_id: int,
    slim_template_path,
    output_path,
) -> dict:
    """
    Rebuilds a cycle's ENTIRE workbook from scratch, using only
    its frozen ReportingCycleParticipant snapshot and every
    AttendanceRecord already stored for it - no original
    Zoom/LMS files needed or read.

    Requires the cycle to have a CURRENT ("frozen") snapshot.
    Deliberately does NOT call capture_snapshot() itself: a cycle
    with no current snapshot is either mid-processing (its first
    file just hasn't gone through generate_from_snapshot() yet -
    capturing here would race that), one of the grandfathered
    pre-feature cycles (June/July/August 2026) that must never get
    a retroactive snapshot at all (see ROSTER_SNAPSHOTS.md ground
    rule 5), or explicitly invalidated by an admin awaiting a
    replacement (see lr/db/roster_snapshot.py's reset/replace
    design) - Regenerate must not bypass that state by capturing
    (or reusing a stale) snapshot on its own. Raises rather than
    silently doing the wrong thing in any of these cases.

    Always replaces output_path with a build from a fresh copy of
    slim_template_path (built in a scratch file and moved over it
    only once complete, so a failure leaves the old report as it
    was) - unlike generate_from_snapshot() (and
    today's generate()), which only replaces the template on a
    cycle's very first file. Regenerate is the one place a full
    rebuild is actually intended, so it doesn't try to detect an
    existing file and add to it.

    Writes attendance directly from AttendanceRecord fields
    (raw_minutes, status, is_corrected) rather than going through
    apply_attendance_updates()'s dataframe/lookup machinery - that
    machinery exists to turn a freshly-parsed file into those same
    three decisions, which regeneration doesn't need to redo since
    the decisions are already sitting in the database. Still
    reuses CompanyReport.apply_cap() and .calculate_totals()
    unchanged, so the cap rule and the totals formulas are the
    exact same code the live pipeline uses.
    """

    cycle = session.get(ReportingCycle, reporting_cycle_id)

    if cycle is not None and cycle.snapshot_status == "invalidated":
        raise SnapshotInvalidatedError(
            f"Reporting cycle {reporting_cycle_id}'s snapshot was reset and "
            f"has not been replaced yet - capture a replacement before "
            f"regenerating this cycle."
        )

    snapshot_rows = get_current_snapshot_rows(session, reporting_cycle_id)

    if not snapshot_rows:

        raise ValueError(
            f"Reporting cycle {reporting_cycle_id} has no roster snapshot - "
            f"Regenerate is only available for cycles processed after the "
            f"roster-snapshot feature shipped (see ROSTER_SNAPSHOTS.md "
            f"ground rule 5)."
        )

    output_path = Path(output_path)

    # Built in a scratch file beside the report and only moved over
    # it once complete: copying the template straight onto the
    # report meant any failure below left a blank template where the
    # real report had been. The scratch name starts with "." so the
    # LMS step's Learning_Report_Cohort*.xlsx glob never sees it.
    scratch_path = output_path.with_name(
        f".rebuild-{uuid.uuid4().hex}-{output_path.name}"
    )

    try:
        summary = _rebuild_into(
            session, reporting_cycle_id, snapshot_rows,
            slim_template_path, scratch_path,
        )
        os.replace(scratch_path, output_path)
    except PermissionError:
        raise PermissionError(
            f"Cannot write '{output_path.name}' - it looks like the "
            f"file is open in Excel (or another program). Please "
            f"close it and run this again."
        )
    finally:
        scratch_path.unlink(missing_ok=True)

    Logger.success(
        f"Regenerated reporting_cycle_id={reporting_cycle_id}: {summary}"
    )

    return summary


def _rebuild_into(
    session, reporting_cycle_id, snapshot_rows, slim_template_path, path
) -> dict:
    """regenerate_cycle()'s build, written to path (a scratch file)."""

    copy2(slim_template_path, path)
    workbook = load_workbook(path)

    _write_snapshot_roster(workbook, session, snapshot_rows)

    email_by_participant_id = {
        row.participant_id: row.email for row in snapshot_rows
    }
    worksheet_names = _worksheet_names_by_company_id(session)
    worksheet_by_participant_id = {
        row.participant_id: worksheet_names.get(row.company_id)
        for row in snapshot_rows
    }

    records = session.execute(
        select(AttendanceRecord, Technology)
        .join(Technology, AttendanceRecord.technology_id == Technology.id)
        .where(AttendanceRecord.reporting_cycle_id == reporting_cycle_id)
    ).all()

    touched_worksheets = set()
    skipped_records = 0

    # A technology that ran more than once this cycle gets one
    # numbered column per session, written by
    # write_technology_sessions() below instead of this loop.
    multi_session = {
        technology.id: technology
        for _, technology in records
        if len(session_dates(session, reporting_cycle_id, technology.id)) > 1
    }

    # Cached per worksheet so repeated lookups across many records
    # don't re-scan the same sheet's header/rows every time.
    column_map_cache: dict[str, dict] = {}
    participant_rows_cache: dict[str, dict] = {}

    for record, technology in records:

        if technology.id in multi_session:
            continue

        sheet_name = worksheet_by_participant_id.get(record.participant_id)
        email = email_by_participant_id.get(record.participant_id)

        if sheet_name is None or email is None or sheet_name not in workbook.sheetnames:
            # Participant isn't in this cycle's snapshot - a SPOC
            # (excluded from every snapshot on purpose) or someone
            # who dropped out before this cycle was captured.
            skipped_records += 1
            continue

        worksheet = workbook[sheet_name]

        if sheet_name not in column_map_cache:
            column_map_cache[sheet_name] = CompanyReport.get_column_mapping(
                worksheet
            )
            participant_rows_cache[sheet_name] = (
                CompanyReport.get_participant_rows(
                    worksheet, column_map_cache[sheet_name]
                )
            )

        column_map = column_map_cache[sheet_name]
        participant_rows = participant_rows_cache[sheet_name]

        row_number = participant_rows.get(email.strip().lower())

        if row_number is None:
            skipped_records += 1
            continue

        technology_column = CompanyReport.find_technology_column(
            column_map, technology.name
        )

        if technology_column is None:
            skipped_records += 1
            continue

        cell = worksheet.cell(row=row_number, column=technology_column)

        if record.status in ("Ignored", "Review"):
            cell.value = record.status
        else:
            cell.value = CompanyReport.apply_cap(
                record.raw_minutes, technology.max_minutes
            )

        if record.is_corrected:
            cell.fill = CORRECTED_FILL
        elif record.status == "Review":
            cell.fill = REVIEW_FILL

        touched_worksheets.add(sheet_name)

    for technology in multi_session.values():
        write_technology_sessions(workbook, session, reporting_cycle_id, technology)

    # Drop every technology column this cycle has no AttendanceRecord
    # for at all - across every company, not just this sheet - so a
    # regenerated report never shows a technology that didn't run
    # that cycle (see ARCHITECTURE_CONTRACT.md's 2026-10 entry).
    # Applied to every valid sheet, touched or not: a company with
    # zero attendance this cycle still has the full template's
    # columns otherwise, and should lose the same ones everyone
    # else does. calculate_totals() must run AFTER this, on every
    # sheet it touched, not just the ones in touched_worksheets -
    # removing columns shifts the remaining ones even on a sheet
    # with no attendance of its own this cycle.
    technologies_this_cycle = {technology.name for _, technology in records}

    for sheet_name in workbook.sheetnames:

        worksheet = workbook[sheet_name]

        if not CompanyReport.is_valid_company_sheet(worksheet):
            continue

        CompanyReport.remove_technology_columns(
            worksheet, keep=technologies_this_cycle
        )
        CompanyReport.calculate_totals(worksheet)

    apply_cohort_hours(workbook, session, reporting_cycle_id)

    workbook.save(path)

    return {
        "snapshot_participants": len(snapshot_rows),
        "attendance_records_applied": len(records) - skipped_records,
        "attendance_records_skipped": skipped_records,
        "worksheets_touched": len(touched_worksheets),
    }
