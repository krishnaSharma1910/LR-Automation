"""
participant_admin.create_participant records the caller's source on
the audit row, so bulk callers are distinguishable from ordinary API
creates. Runs against a real database; the throwaway row is removed.
"""

from sqlalchemy import select

from lr.db.models import Company, Participant, ParticipantAuditLog
from lr.db.participant_admin import create_participant
from lr.db.session import get_session

EMAIL = "pytest.participantadmin.source@example-test.com"


def _remove(session) -> None:
    ids = select(Participant.id).where(Participant.email == EMAIL)
    session.query(ParticipantAuditLog).filter(
        ParticipantAuditLog.participant_id.in_(ids)
    ).delete(synchronize_session=False)
    session.query(Participant).filter_by(email=EMAIL).delete()
    session.commit()


def _audit_source(session, participant_id: int) -> str:
    return session.execute(
        select(ParticipantAuditLog.source).where(
            ParticipantAuditLog.participant_id == participant_id,
            ParticipantAuditLog.field == "created",
        )
    ).scalar_one()


def test_create_records_the_given_source():
    session = get_session()
    company_id = session.execute(select(Company.id).limit(1)).scalar_one()
    _remove(session)

    try:
        participant, error = create_participant(
            session, "Pytest Source", EMAIL, company_id,
            changed_by="pytest", source="dataverse_reconciliation:test",
        )
        assert error is None, error
        assert _audit_source(session, participant.id) == "dataverse_reconciliation:test"
    finally:
        _remove(session)
        session.close()


def test_source_still_defaults_to_api():
    session = get_session()
    company_id = session.execute(select(Company.id).limit(1)).scalar_one()
    _remove(session)

    try:
        participant, error = create_participant(session, "Pytest Source", EMAIL, company_id)
        assert error is None, error
        assert _audit_source(session, participant.id) == "api"
    finally:
        _remove(session)
        session.close()
