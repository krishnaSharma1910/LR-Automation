"""
=========================================================
Learning Report Automation

Module:
    lr/deep_mentoring/roster_linker.py

Purpose:
    Resolves each of the 271 roster rows to at most one ACTIVE
    Postgres participant, before any Zoom matching happens. The
    roster workbook is form data people typed themselves - its
    "Your Registered Email ID" is sometimes a different address
    of the same person (a personal Gmail, a work address missing
    a subdomain like "in.bosch.com" vs "bosch.com"). Three roster
    rows already prove this (see phase0_candidates.csv - all 3
    have exactly one 100-score candidate under a different
    email). Getting this wrong doesn't just leave a blank
    company column: if the roster lists someone under the wrong
    email and they attend Zoom with their REAL registered email,
    matching on the roster email alone marks them absent while
    an unrelated "unknown attendee" shows up instead. See
    matcher.py's docstring for how a linked row's full identity
    (not just its roster email) is used downstream.

    Three ways a row ends up LINKED:

    1. exact_email - the roster email matches exactly one active
       participant's email, AND the roster name and that
       participant's name aren't too dissimilar
       (name_similarity >= 50), AND the names corroborate on more
       than the first name (surname_corroborates(), below). Short
       of either, an exact email match still isn't trusted
       blindly - someone typing a colleague's address by mistake
       must not silently link to that colleague - it goes to
       review instead. The surname check exists because a shared
       first name alone carries name_similarity well past 50
       ("A Shrotriya" vs "A Chaturvedi" scored 64.9 and
       auto-linked).
    2. name_plus_username - no exact email match, but exactly one
       active participant has an exact name-token match, AND the
       roster and participant email usernames are similar enough
       (username_similarity >= 60) to corroborate it's the same
       person under a different address.
    3. name_plus_company - same exact-name-match requirement, but
       corroborated by the roster's free-text organization
       instead (loose, case-insensitive substring either way -
       "BGSW" won't match "Bosch", so a Bosch employee whose
       organization field says "BGSW" still needs the username
       test to corroborate, not this one).
    4. manual_override - roster_overrides.csv named this
       participant explicitly. Always wins over 1-3 (see
       apply_roster_overrides()). Never written by this program -
       only read.

    Anything else - no exact email match and either no exact
    name match, more than one exact name match (ambiguous), or
    an exact name match with neither corroboration - goes to
    review, same shape as an email-name mismatch (case 1's
    review branch): top 3 candidates by the stronger of
    name_similarity/username_similarity, scores included even
    when weak (no floor - see matcher.py's identical stance on
    Zoom-attendee review candidates).

Version:
    v1.0.0

Author:
    Krishna Sharma
=========================================================
"""

import difflib
import re
from dataclasses import dataclass, field

from lr.deep_mentoring.roster import normalize_email, normalized_token_set
from lr.reconciliation.name_reconciliation import name_similarity, username_similarity

EMAIL_NAME_MISMATCH_FLOOR = 50
USERNAME_CORROBORATION_FLOOR = 60
MAX_LINK_CANDIDATES = 3

# Two name tokens count as the same word at this character
# similarity or above (difflib ratio, 0-100) - "Chaturvedi" vs
# "Chathurvedi" is 95, two unrelated surnames are far below.
NAME_TOKEN_MATCH_FLOOR = 80

SURNAME_MISMATCH_REASON = "email matches, surname differs"
SURNAME_MISMATCH_CODE = "email_surname_mismatch"


def _name_tokens(name) -> list:
    """Lower-cased words in order, apostrophes dropped
    ("D'Souza" -> "dsouza") and any other punctuation treated
    as a separator ("A.K. Rao" -> "a", "k", "rao")."""

    text = re.sub(r"['\u2019]", "", str(name or "").lower())

    return re.findall(r"[^\W\d_]+", text)


def _token_pair_score(a: str, b: str) -> tuple:
    """(score, is_initial) for two name tokens, or (0, False)
    when they don't match. A one-letter token matches any token
    starting with that letter, as an initial."""

    if a == b:
        return 100.0, len(a) == 1

    if len(a) == 1 or len(b) == 1:
        return (50.0, True) if a[0] == b[0] else (0.0, False)

    ratio = difflib.SequenceMatcher(None, a, b).ratio() * 100

    return (ratio, False) if ratio >= NAME_TOKEN_MATCH_FLOOR else (0.0, False)


def _matched_token_pairs(tokens_a: list, tokens_b: list) -> list:
    """One-to-one token alignment, best-scoring pairs first -
    order-insensitive, so "Chaturvedi Anuradha" aligns with
    "Anuradha Chaturvedi" word for word. Returns
    [(index_a, index_b, is_initial), ...]."""

    scored = []

    for i, a in enumerate(tokens_a):
        for j, b in enumerate(tokens_b):
            score, is_initial = _token_pair_score(a, b)
            if score:
                scored.append((score, i, j, is_initial))

    scored.sort(key=lambda item: (-item[0], item[1], item[2]))

    used_a, used_b, pairs = set(), set(), []

    for _, i, j, is_initial in scored:
        if i in used_a or j in used_b:
            continue
        used_a.add(i)
        used_b.add(j)
        pairs.append((i, j, is_initial))

    return pairs


def surname_corroborates(roster_name, participant_name) -> bool:
    """
    Whether two names agree on more than a first name.

    Both names are split into words and aligned one-to-one in any
    order, each word matching at most one word on the other side:
    exactly, fuzzily (NAME_TOKEN_MATCH_FLOOR - spelling variants),
    or as an initial ("C" for "Chaturvedi").

    - Both names have two or more words: at least two words must
      align, and at least one of them must be a whole word, not
      an initial. With two aligned words, at least one is a
      non-first word on one side - a surname, a middle name, or
      a reversed name - so a shared first name alone never
      passes, and neither do two bare initials.
    - Either name is a single word: there is no surname on that
      side to disagree with. The single word must align with a
      word on the other side as a whole word (not an initial);
      that is enough. Sending every one-word name to review would
      flood it - Participant_Master often holds only a first
      name - while the exact email match plus a matching word is
      the same evidence the old rule accepted.
    """

    tokens_a = _name_tokens(roster_name)
    tokens_b = _name_tokens(participant_name)

    if not tokens_a or not tokens_b:
        return False

    pairs = _matched_token_pairs(tokens_a, tokens_b)
    whole_word_pairs = [pair for pair in pairs if not pair[2]]

    if len(tokens_a) == 1 or len(tokens_b) == 1:
        return bool(whole_word_pairs)

    return len(pairs) >= 2 and bool(whole_word_pairs)


@dataclass
class RosterLink:

    roster_row: dict
    participant: dict | None = None
    method: str = "unlinked"  # exact_email | name_plus_username | name_plus_company | manual_override | unlinked
    score: float | None = None
    review: bool = False
    review_reason: str | None = None
    candidates: list = field(default_factory=list)
    # Only set when a manual_override resolved a row that automatic
    # linking had flagged for review (e.g. an exact-email match with
    # a name that looked unrelated) - keeps that discrepancy visible
    # on the Roster Links sheet instead of letting it disappear the
    # moment Krishna confirms it. None for a routine override or a
    # clean automatic link.
    note: str | None = None
    # Why a row went to review, when the reason needs handling
    # elsewhere: SURNAME_MISMATCH_CODE on an exact-email match whose
    # names don't agree on a surname - db_import.py leaves such a
    # row's EXISTING link alone rather than raising a review row
    # (the surname check applies to new links only).
    review_code: str | None = None


def _company_loosely_matches(organization: str, company_name: str) -> bool:

    if not organization or not company_name:
        return False

    org = organization.strip().lower()
    company = company_name.strip().lower()

    return org in company or company in org


def _top_candidates(roster_row: dict, active_participants: list) -> list:
    """Same shape/behavior as phase0_candidates.csv: max of
    name_similarity and username_similarity per candidate, top 3,
    no confidence floor - a weak candidate is still worth showing
    to an admin deciding between "nobody" and "probably this
    person"."""

    scored = []

    for participant in active_participants:

        name_score = name_similarity(roster_row["name"], participant["name"])

        username_score = (
            username_similarity(roster_row["email"], participant["email"])
            if roster_row["email"]
            else 0.0
        )

        combined = max(name_score, username_score)

        scored.append((combined, name_score, username_score, participant))

    scored.sort(key=lambda item: item[0], reverse=True)

    return [
        {
            "candidate_name": participant["name"],
            "candidate_email": participant["email"],
            "name_score": round(name_score, 1),
            "username_score": round(username_score, 1),
            "score": round(combined, 1),
        }
        for combined, name_score, username_score, participant in scored[:MAX_LINK_CANDIDATES]
    ]


def link_roster_row(roster_row: dict, active_participants: list) -> RosterLink:

    by_email = {p["email"]: p for p in active_participants}

    exact_email_match = by_email.get(roster_row["email"]) if roster_row["email"] else None

    if exact_email_match is not None:

        score = name_similarity(roster_row["name"], exact_email_match["name"])

        if score >= EMAIL_NAME_MISMATCH_FLOOR and surname_corroborates(
            roster_row["name"], exact_email_match["name"]
        ):

            return RosterLink(
                roster_row, exact_email_match, "exact_email", round(score, 1)
            )

        review_code = None

        if score >= EMAIL_NAME_MISMATCH_FLOOR:

            review_code = SURNAME_MISMATCH_CODE
            review_reason = (
                f"{SURNAME_MISMATCH_REASON[0].upper()}{SURNAME_MISMATCH_REASON[1:]}: "
                f"roster name '{roster_row['name']}' vs participant "
                f"'{exact_email_match['name']}' ({exact_email_match['email']}) "
                f"don't agree on a surname (name score {round(score, 1)}) "
                "- confirm before linking."
            )

        else:

            review_reason = (
                f"Roster email matches participant "
                f"'{exact_email_match['name']}' "
                f"({exact_email_match['email']}), but the names look "
                f"unrelated (score {round(score, 1)}) - confirm before "
                "linking."
            )

        return RosterLink(
            roster_row, None, "unlinked", round(score, 1), review=True,
            review_reason=review_reason, review_code=review_code,
            candidates=[{
                "candidate_name": exact_email_match["name"],
                "candidate_email": exact_email_match["email"],
                "name_score": round(score, 1),
                "username_score": 100.0,
                "score": round(score, 1),
            }],
        )

    exact_name_matches = [
        p for p in active_participants
        if normalized_token_set(p["name"]) == normalized_token_set(roster_row["name"])
    ]

    if len(exact_name_matches) == 1:

        participant = exact_name_matches[0]

        username_score = (
            username_similarity(roster_row["email"], participant["email"])
            if roster_row["email"]
            else 0.0
        )

        if username_score >= USERNAME_CORROBORATION_FLOOR:

            return RosterLink(
                roster_row, participant, "name_plus_username",
                round(username_score, 1),
            )

        if _company_loosely_matches(roster_row["organization"], participant["company_name"]):

            return RosterLink(
                roster_row, participant, "name_plus_company", 100.0,
            )

        # Exact name match, but nothing corroborates it - could be
        # a same-named stranger. Falls through to review below;
        # that participant is the natural top candidate there
        # (name score 100 puts it first in _top_candidates on its
        # own, no special-casing needed).
        review_reason = (
            f"Exactly one name match ('{participant['name']}'), but "
            "neither the email username nor the organization "
            "corroborates it - confirm before linking."
        )

    elif len(exact_name_matches) > 1:

        review_reason = (
            f"{len(exact_name_matches)} active participants share the "
            "exact name - ambiguous, never auto-linked."
        )

    else:

        review_reason = "No exact name match and no exact email match."

    return RosterLink(
        roster_row, None, "unlinked", None, review=True,
        review_reason=review_reason,
        candidates=_top_candidates(roster_row, active_participants),
    )


def apply_roster_overrides(link: RosterLink, overrides: dict, by_email: dict) -> RosterLink:
    """roster_overrides.csv always wins over automatic linking -
    see roster_linker.py's module docstring. Never called with an
    override this module generated itself; overrides are only
    ever read, never written, here."""

    override_email = overrides.get(link.roster_row["email"])

    if override_email is None:
        return link

    participant = by_email.get(override_email)

    if participant is None:

        return RosterLink(
            link.roster_row, None, "unlinked", None, review=True,
            review_reason=(
                f"roster_overrides.csv assigns '{override_email}', which "
                "isn't an active participant - left unlinked."
            ),
            candidates=link.candidates,
        )

    note = (
        f"Overrides an automatic-linking flag: {link.review_reason}"
        if link.review_reason else None
    )

    return RosterLink(
        link.roster_row, participant, "manual_override", 100.0, note=note
    )


def link_roster(roster_rows: list, active_participants: list, overrides: dict) -> list:
    """Links every roster row. overrides: {roster_email:
    participant_email}, from cli.load_roster_overrides()."""

    by_email = {p["email"]: p for p in active_participants}

    links = []

    for roster_row in roster_rows:

        link = link_roster_row(roster_row, active_participants)

        link = apply_roster_overrides(link, overrides, by_email)

        links.append(link)

    return links
