"""investigation reports, and two restricted database users for the AI investigator"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None

# Only what the four tools need. Left out on purpose: account numbers, event metadata,
# idempotency keys, analyst notes and the audit log.
READ = {
    "accounts": "id, type, typical_daily_amount_paise, created_at",
    "users": "id, account_id, role",
    "devices": "id, user_id, fingerprint, first_seen_at",
    "beneficiaries": "id, account_id, bank_code, added_at",
    "events": "id, type, account_id, user_id, device_id, ip, transfer_id, occurred_at",
    "transfers": "id, account_id, beneficiary_id, amount_paise, maker_id, checker_id, remarks,"
    " status, created_at",
    "decisions": "id, transfer_id, action, rule_score, ml_score, reasons, created_at",
    "alerts": "id, decision_id, status, created_at",
}
REPORT = "status, summary, timeline, evidence_ids, recommendation, model, failure"


def upgrade() -> None:
    op.add_column(
        "investigations",
        sa.Column("timeline", postgresql.JSONB(), server_default="[]", nullable=False),
    )
    op.add_column("investigations", sa.Column("model", sa.String(64), nullable=True))
    op.add_column("investigations", sa.Column("failure", sa.String(64), nullable=True))
    op.add_column(
        "investigations", sa.Column("attempts", sa.Integer(), server_default="1", nullable=False)
    )
    op.add_column(
        "investigations",
        sa.Column(
            "started_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
    )
    # One report per alert. This is also what stops two workers from taking the same alert.
    op.drop_index("ix_investigations_alert_id", "investigations")
    op.create_unique_constraint("uq_investigations_alert_id", "investigations", ["alert_id"])

    for user in ("fraud_agent_read", "fraud_agent_write"):
        op.execute(f"""
            DO $$ BEGIN
                CREATE ROLE {user} NOLOGIN;
            EXCEPTION WHEN duplicate_object OR unique_violation THEN NULL;
            END $$
        """)
    for table, columns in READ.items():
        op.execute(f"GRANT SELECT ({columns}) ON {table} TO fraud_agent_read")
    op.execute("GRANT SELECT (id, status, created_at) ON alerts TO fraud_agent_write")
    op.execute(
        f"GRANT SELECT, INSERT, UPDATE ({REPORT}, attempts, started_at)"
        " ON investigations TO fraud_agent_write"
    )
    # Only the investigator writes reports. The API just shows them.
    op.execute("REVOKE ALL ON investigations FROM fraud_app")
    op.execute("GRANT SELECT ON investigations TO fraud_app")


def downgrade() -> None:
    op.execute("REVOKE ALL ON investigations FROM fraud_app")
    op.execute(
        "GRANT SELECT, INSERT, UPDATE (status, summary, evidence_ids, recommendation)"
        " ON investigations TO fraud_app"
    )
    # Revoking on a table also revokes its column privileges. The users themselves stay,
    # because other databases on this server may use them.
    for table in READ:
        op.execute(f"REVOKE ALL ON {table} FROM fraud_agent_read")
    op.execute("REVOKE ALL ON alerts, investigations FROM fraud_agent_write")
    op.drop_constraint("uq_investigations_alert_id", "investigations")
    op.create_index("ix_investigations_alert_id", "investigations", ["alert_id"])
    for column in ("started_at", "attempts", "failure", "model", "timeline"):
        op.drop_column("investigations", column)
