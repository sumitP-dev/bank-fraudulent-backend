"""create the restricted database user for the API"""

from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None

# Accounts and users are read-only, history can only be added to, and nothing can be deleted.
GRANTS = {
    "accounts": "SELECT",
    "users": "SELECT",
    "devices": "SELECT, INSERT",
    "beneficiaries": "SELECT, INSERT",
    "events": "SELECT, INSERT",
    "transfers": "SELECT, INSERT, UPDATE (status)",
    "decisions": "SELECT, INSERT",
    "alerts": "SELECT, INSERT, UPDATE (status, assigned_to, closed_at)",
    "investigations": "SELECT, INSERT, UPDATE (status, summary, evidence_ids, recommendation)",
    "audit_log": "SELECT, INSERT",
}


def upgrade() -> None:
    # Users belong to the whole server, so another database may have created it already.
    # It cannot log in until scripts/set_app_password.py gives it a password.
    op.execute("""
        DO $$ BEGIN
            CREATE ROLE fraud_app NOLOGIN;
        EXCEPTION WHEN duplicate_object OR unique_violation THEN NULL;
        END $$
    """)
    for table, privileges in GRANTS.items():
        op.execute(f"GRANT {privileges} ON {table} TO fraud_app")


def downgrade() -> None:
    # The user itself stays, because other databases on this server may use it.
    for table in GRANTS:
        op.execute(f"REVOKE ALL ON {table} FROM fraud_app")
