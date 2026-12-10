# ruff: noqa: E501
"""Snapshotted approval decisions and phase-targeted request deliveries."""

import sqlalchemy as sa
from alembic import op

revision = "0011"
down_revision = "0010"
branch_labels = None
depends_on = None


CONTENT = """
(kind = 'MESSAGE' AND status IS NULL AND body_encrypted IS NOT NULL AND decision_id IS NULL) OR
(kind = 'STATUS' AND status IS NOT NULL AND status IN
 ('IN_REVIEW','NEEDS_INFORMATION','READY_FOR_APPROVAL','REJECTED','IN_PROGRESS','CLOSED') AND decision_id IS NULL) OR
(kind = 'WORKFLOW' AND status IS NOT NULL AND status IN ('IN_REVIEW','CLOSED') AND decision_id IS NULL) OR
(kind = 'DECISION' AND decision_id IS NOT NULL AND status IS NOT NULL AND status IN ('IN_REVIEW','IN_PROGRESS','CLOSED')) OR
(kind = 'ROUTED' AND status IS NOT NULL AND status = 'IN_PROGRESS' AND decision_id IS NULL)
"""


def upgrade():
    op.create_table(
        "request_workflows",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("reimbursement_id", sa.Uuid(), nullable=True),
        sa.Column("signature_id", sa.Uuid(), nullable=True),
        sa.Column("approval_policy", sa.String(3), nullable=False),
        sa.Column("legacy_rejection_id", sa.Uuid(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("clock_timestamp()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("reimbursement_id"),
        sa.UniqueConstraint("signature_id"),
        sa.ForeignKeyConstraint(
            ["reimbursement_id"], ["reimbursement_requests.id"], ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(["signature_id"], ["signature_requests.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(
            ["legacy_rejection_id"],
            ["request_updates.id"],
            ondelete="RESTRICT",
            name="fk_workflow_legacy_rejection",
        ),
        sa.CheckConstraint(
            "num_nonnulls(reimbursement_id, signature_id) = 1", name="workflow_target"
        ),
        sa.CheckConstraint("approval_policy IN ('ALL','ANY')", name="workflow_policy"),
    )
    op.create_table(
        "workflow_approvers",
        sa.Column("workflow_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.PrimaryKeyConstraint("workflow_id", "user_id"),
        sa.ForeignKeyConstraint(["workflow_id"], ["request_workflows.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="RESTRICT"),
    )
    op.create_index("ix_workflow_approvers_user_id", "workflow_approvers", ["user_id"])
    op.create_table(
        "approval_decisions",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("workflow_id", sa.Uuid(), nullable=False),
        sa.Column("approver_id", sa.Uuid(), nullable=False),
        sa.Column("decision", sa.String(6), nullable=False),
        sa.Column("automatic", sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.Column("reason_encrypted", sa.Text(), nullable=True),
        sa.Column("client_token", sa.Uuid(), nullable=False),
        sa.Column("request_hash", sa.String(64), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("clock_timestamp()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.ForeignKeyConstraint(["workflow_id"], ["request_workflows.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["approver_id"], ["users.id"], ondelete="RESTRICT"),
        sa.UniqueConstraint("workflow_id", "approver_id", name="uq_approval_decider"),
        sa.UniqueConstraint("workflow_id", "client_token", name="uq_approval_retry"),
        sa.CheckConstraint("decision IN ('ACCEPT','REJECT')", name="approval_choice"),
        sa.CheckConstraint(
            "(decision = 'REJECT' AND reason_encrypted IS NOT NULL AND length(reason_encrypted) > 0 AND NOT automatic) OR (decision = 'ACCEPT' AND reason_encrypted IS NULL)",
            name="approval_reason",
        ),
    )
    op.create_index("ix_approval_decisions_workflow_id", "approval_decisions", ["workflow_id"])
    op.add_column("request_updates", sa.Column("decision_id", sa.Uuid(), nullable=True))
    op.create_foreign_key(
        "fk_update_approval_decision",
        "request_updates",
        "approval_decisions",
        ["decision_id"],
        ["id"],
        ondelete="RESTRICT",
    )
    op.create_unique_constraint(
        "uq_request_updates_decision_id", "request_updates", ["decision_id"]
    )
    op.drop_constraint("request_update_content", "request_updates", type_="check")
    op.create_check_constraint("request_update_content", "request_updates", CONTENT)
    op.create_table(
        "request_deliveries",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("update_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=True),
        sa.Column("role", sa.String(10), nullable=True),
        sa.Column("purpose", sa.String(10), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.ForeignKeyConstraint(["update_id"], ["request_updates.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="RESTRICT"),
        sa.CheckConstraint("num_nonnulls(user_id, role) = 1", name="delivery_recipient"),
        sa.CheckConstraint("role IS NULL OR role IN ('ADMIN','ACCOUNTANT')", name="delivery_role"),
        sa.CheckConstraint("purpose IN ('APPROVAL','PROCESSING','INFO')", name="delivery_purpose"),
        sa.UniqueConstraint("update_id", "user_id", name="uq_delivery_user"),
        sa.UniqueConstraint("update_id", "role", name="uq_delivery_role"),
    )
    for column in ("update_id", "user_id", "role"):
        op.create_index(f"ix_request_deliveries_{column}", "request_deliveries", [column])
    op.execute("""
    CREATE FUNCTION request_workflow_phase(wid uuid) RETURNS text LANGUAGE sql STABLE AS $$
      SELECT CASE
        WHEN w.legacy_rejection_id IS NOT NULL OR EXISTS (
          SELECT 1 FROM approval_decisions d WHERE d.workflow_id=w.id AND d.decision='REJECT'
        ) THEN 'CLOSED'
        WHEN (SELECT count(*) FROM workflow_approvers a WHERE a.workflow_id=w.id)>0 AND (
          (w.approval_policy='ANY' AND EXISTS (SELECT 1 FROM approval_decisions d WHERE d.workflow_id=w.id AND d.decision='ACCEPT')) OR
          (w.approval_policy='ALL' AND
            (SELECT count(*) FROM approval_decisions d WHERE d.workflow_id=w.id AND d.decision='ACCEPT') =
            (SELECT count(*) FROM workflow_approvers a WHERE a.workflow_id=w.id))
        ) THEN 'IN_PROGRESS' ELSE 'IN_REVIEW' END FROM request_workflows w WHERE w.id=wid;
    $$;
    """)
    # Adopt existing originals without rewriting them or treating old review labels as approvals.
    for table, link, approvers in (
        ("reimbursement_requests", "reimbursement_id", "reimbursement_approvers"),
        ("signature_requests", "signature_id", "signature_approvers"),
    ):
        op.execute(f"""
        INSERT INTO request_workflows(id,{link},approval_policy,legacy_rejection_id)
        SELECT gen_random_uuid(),r.id,CASE WHEN r.project_id IS NULL THEN 'ANY' ELSE coalesce(r.approval_policy,'ALL') END,
          (SELECT u.id FROM request_updates u WHERE u.{link}=r.id AND u.kind='STATUS'
           AND u.id=(SELECT v.id FROM request_updates v WHERE v.{link}=r.id AND v.kind='STATUS' ORDER BY v.sequence DESC LIMIT 1)
           AND u.status='REJECTED')
        FROM {table} r;
        INSERT INTO workflow_approvers(workflow_id,user_id)
        SELECT w.id,a.user_id FROM request_workflows w JOIN {table} r ON r.id=w.{link}
        JOIN {approvers} a ON a.request_id=r.id WHERE r.project_id IS NOT NULL;
        INSERT INTO workflow_approvers(workflow_id,user_id)
        SELECT w.id,u.id FROM request_workflows w JOIN {table} r ON r.id=w.{link}
        CROSS JOIN users u JOIN user_roles ur ON ur.user_id=u.id
        WHERE r.project_id IS NULL AND u.is_active AND ur.role='ADMIN';
        INSERT INTO approval_decisions(id,workflow_id,approver_id,decision,automatic,client_token,request_hash)
        SELECT gen_random_uuid(),w.id,r.requester_id,'ACCEPT',true,gen_random_uuid(),repeat(md5(gen_random_uuid()::text),2)
        FROM request_workflows w JOIN {table} r ON r.id=w.{link}
        JOIN workflow_approvers a ON a.workflow_id=w.id AND a.user_id=r.requester_id
        WHERE w.legacy_rejection_id IS NULL;
        INSERT INTO request_updates(id,{link},author_id,client_token,request_hash,kind,status)
        SELECT gen_random_uuid(),r.id,r.requester_id,gen_random_uuid(),repeat(md5(gen_random_uuid()::text),2),'WORKFLOW',
          CASE WHEN w.legacy_rejection_id IS NOT NULL THEN 'CLOSED' ELSE 'IN_REVIEW' END
        FROM request_workflows w JOIN {table} r ON r.id=w.{link};
        INSERT INTO request_deliveries(id,update_id,user_id,purpose)
        SELECT gen_random_uuid(),u.id,a.user_id,'APPROVAL' FROM request_updates u
        JOIN request_workflows w ON w.{link}=u.{link} JOIN {table} r ON r.id=u.{link}
        JOIN workflow_approvers a ON a.workflow_id=w.id
        WHERE u.kind='WORKFLOW' AND u.status='IN_REVIEW' AND r.project_id IS NOT NULL AND a.user_id<>r.requester_id;
        INSERT INTO request_deliveries(id,update_id,role,purpose)
        SELECT gen_random_uuid(),u.id,'ADMIN','APPROVAL' FROM request_updates u JOIN {table} r ON r.id=u.{link}
        WHERE u.kind='WORKFLOW' AND u.status='IN_REVIEW' AND r.project_id IS NULL;
        INSERT INTO request_updates(id,{link},author_id,client_token,request_hash,kind,status,decision_id)
        SELECT gen_random_uuid(),r.id,d.approver_id,gen_random_uuid(),repeat(md5(gen_random_uuid()::text),2),'DECISION',request_workflow_phase(w.id),d.id
        FROM approval_decisions d JOIN request_workflows w ON w.id=d.workflow_id JOIN {table} r ON r.id=w.{link};
        INSERT INTO request_updates(id,{link},author_id,client_token,request_hash,kind,status)
        SELECT gen_random_uuid(),r.id,r.requester_id,gen_random_uuid(),repeat(md5(gen_random_uuid()::text),2),'ROUTED','IN_PROGRESS'
        FROM request_workflows w JOIN {table} r ON r.id=w.{link} WHERE request_workflow_phase(w.id)='IN_PROGRESS';
        INSERT INTO request_deliveries(id,update_id,role,purpose)
        SELECT gen_random_uuid(),u.id,'{"ADMIN" if link == "signature_id" else "ACCOUNTANT"}','PROCESSING'
        FROM request_updates u WHERE u.kind='ROUTED' AND u.{link} IS NOT NULL;
        INSERT INTO request_deliveries(id,update_id,user_id,purpose)
        SELECT gen_random_uuid(),u.id,r.requester_id,'INFO' FROM request_updates u JOIN {table} r ON r.id=u.{link} WHERE u.kind='ROUTED';
        """)
    op.execute("""
    CREATE FUNCTION guard_approval_original() RETURNS trigger LANGUAGE plpgsql AS $$
    BEGIN RAISE EXCEPTION 'Approval snapshots, decisions and deliveries cannot be rewritten'; END;
    $$;
    CREATE FUNCTION guard_approval_insert() RETURNS trigger LANGUAGE plpgsql AS $$
    DECLARE owner_id uuid; project uuid;
    BEGIN
      IF NOT EXISTS (SELECT 1 FROM workflow_approvers WHERE workflow_id=NEW.workflow_id AND user_id=NEW.approver_id) THEN
        RAISE EXCEPTION 'User is not a required approver';
      END IF;
      IF request_workflow_phase(NEW.workflow_id)<>'IN_REVIEW' THEN
        RAISE EXCEPTION 'Approval round is already resolved';
      END IF;
      SELECT coalesce(r.requester_id,s.requester_id),coalesce(r.project_id,s.project_id) INTO owner_id,project FROM request_workflows w
        LEFT JOIN reimbursement_requests r ON r.id=w.reimbursement_id LEFT JOIN signature_requests s ON s.id=w.signature_id
        WHERE w.id=NEW.workflow_id;
      IF NOT EXISTS (SELECT 1 FROM users WHERE id=NEW.approver_id AND is_active) THEN
        RAISE EXCEPTION 'Approver must be active';
      END IF;
      IF project IS NULL AND NOT EXISTS (SELECT 1 FROM user_roles WHERE user_id=NEW.approver_id AND role='ADMIN') THEN
        RAISE EXCEPTION 'General requests require an active admin';
      END IF;
      IF NEW.automatic AND (NEW.approver_id<>owner_id OR NEW.decision<>'ACCEPT') THEN
        RAISE EXCEPTION 'Only the submitting approver can be automatically accepted';
      END IF;
      RETURN NEW;
    END;
    $$;
    CREATE TRIGGER approval_insert_guard BEFORE INSERT ON approval_decisions FOR EACH ROW EXECUTE FUNCTION guard_approval_insert();
    """)
    for table in (
        "request_workflows",
        "workflow_approvers",
        "approval_decisions",
        "request_deliveries",
    ):
        op.execute(
            f"CREATE TRIGGER {table}_original_guard BEFORE UPDATE OR DELETE ON {table} FOR EACH ROW EXECUTE FUNCTION guard_approval_original()"
        )


def downgrade():
    op.execute("""DO $$ BEGIN
      IF EXISTS (SELECT 1 FROM request_workflows) THEN
        RAISE EXCEPTION 'Cannot remove retained approval workflows';
      END IF;
    END; $$;""")
    op.drop_table("request_deliveries")
    op.drop_constraint("fk_update_approval_decision", "request_updates", type_="foreignkey")
    op.drop_constraint("uq_request_updates_decision_id", "request_updates", type_="unique")
    op.drop_constraint("request_update_content", "request_updates", type_="check")
    op.drop_column("request_updates", "decision_id")
    op.create_check_constraint(
        "request_update_content",
        "request_updates",
        "(kind='MESSAGE' AND status IS NULL AND body_encrypted IS NOT NULL) OR (kind='STATUS' AND status IS NOT NULL AND status IN ('IN_REVIEW','NEEDS_INFORMATION','READY_FOR_APPROVAL','REJECTED'))",
    )
    op.drop_table("approval_decisions")
    op.drop_table("workflow_approvers")
    op.execute("DROP FUNCTION request_workflow_phase(uuid)")
    op.drop_table("request_workflows")
    op.execute("DROP FUNCTION guard_approval_insert(); DROP FUNCTION guard_approval_original();")
