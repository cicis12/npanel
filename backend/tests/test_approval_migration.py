import uuid
from datetime import date
from decimal import Decimal
from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.accounting.models import ApprovalPolicy
from app.approvals.models import ApprovalDecision, RequestWorkflow, WorkflowApprover
from app.approvals.service import phase
from app.auth.models import Role
from app.reimbursements.models import ReimbursementApprover, ReimbursementRequest
from app.request_updates.models import RequestUpdate
from tests.test_auth import create_user
from tests.test_auth import settings as settings


def test_upgrade_preserves_originals_and_history_and_does_not_treat_review_as_approval(
    db_engine, settings
):
    config = Config(str(Path(__file__).parents[1] / "alembic.ini"))
    with db_engine.begin() as connection:
        config.attributes["connection"] = connection
        command.downgrade(config, "0010")
    owner, _ = create_user(db_engine, [Role.PROJECT_MANAGER])
    admin, _ = create_user(db_engine, [Role.ADMIN])
    other, _ = create_user(db_engine, [Role.PROJECT_MANAGER])
    ids = []
    with Session(db_engine) as db:
        for index, policy in enumerate(
            (ApprovalPolicy.ALL, ApprovalPolicy.ANY, ApprovalPolicy.ALL)
        ):
            # Seed the historical schema without the current Project mapper's later columns.
            project_id = uuid.uuid4()
            db.execute(
                text(
                    "INSERT INTO projects(id,code,name,start_date,main_admin_id,"
                    "created_by,approval_policy) "
                    "VALUES(:id,:code,:name,:start,:admin,:admin,:policy)"
                ),
                dict(
                    id=project_id,
                    code=f"OLD-{index}",
                    name=f"Historical project {index}",
                    start=date(2026, 1, 1),
                    admin=admin,
                    policy=str(policy),
                ),
            )
            for user_id in (owner, other):
                db.execute(
                    text(
                        "INSERT INTO project_approvers(project_id,user_id) VALUES(:project,:user)"
                    ),
                    dict(project=project_id, user=user_id),
                )
            row = ReimbursementRequest(
                project_id=project_id,
                requester_id=owner,
                client_token=uuid.uuid4(),
                request_hash="a" * 64,
                document_fingerprint="b" * 64,
                title=f"Retained request {index}",
                description="Original purpose",
                amount=Decimal("123.45"),
                currency="PLN",
                request_kind="TRANSFER",
                paid_on=None,
                personally_paid=False,
                payout_method=None,
                payout_encrypted=None,
                evidence_kind="KSEF",
                document_number=f"FV-{index}",
                document_date=date(2026, 12, 4),
                seller_name="Supplier",
                seller_tax_id="8567346215",
                document_gross_amount=Decimal("123.45"),
                document_currency="PLN",
                approval_policy=str(policy),
            )
            db.add(row)
            db.flush()
            db.add_all(
                [ReimbursementApprover(request_id=row.id, user_id=user) for user in (owner, other)]
            )
            legacy = uuid.uuid4()
            db.execute(
                text(
                    "INSERT INTO request_updates(id,reimbursement_id,author_id,client_token,"
                    "request_hash,kind,status,body_encrypted) VALUES "
                    "(:id,:request,:author,:token,:hash,'STATUS',:status,:body)"
                ),
                {
                    "id": legacy,
                    "request": row.id,
                    "author": admin,
                    "token": uuid.uuid4(),
                    "hash": "c" * 64,
                    "status": "REJECTED" if index == 2 else "READY_FOR_APPROVAL",
                    "body": settings.encrypt("Legacy reason"),
                },
            )
            ids.append((row.id, legacy))
        db.commit()
    with db_engine.begin() as connection:
        config.attributes["connection"] = connection
        command.upgrade(config, "head")
    with Session(db_engine) as db:
        for index, (request_id, event_id) in enumerate(ids):
            row = db.get(ReimbursementRequest, request_id)
            assert row.description == "Original purpose" and row.amount == Decimal("123.45")
            assert row.status == "SUBMITTED"
            assert (
                settings.decrypt(db.get(RequestUpdate, event_id).body_encrypted) == "Legacy reason"
            )
            workflow = db.scalar(
                select(RequestWorkflow).where(RequestWorkflow.reimbursement_id == request_id)
            )
            assert phase(db, workflow) == (
                "CLOSED" if index == 2 else "IN_PROGRESS" if index == 1 else "IN_REVIEW"
            )
            assert (
                len(
                    list(
                        db.scalars(
                            select(WorkflowApprover).where(
                                WorkflowApprover.workflow_id == workflow.id
                            )
                        )
                    )
                )
                == 2
            )
            decisions = list(
                db.scalars(
                    select(ApprovalDecision).where(ApprovalDecision.workflow_id == workflow.id)
                )
            )
            assert len(decisions) == (0 if index == 2 else 1)
            if decisions:
                assert decisions[0].automatic and decisions[0].approver_id == owner
