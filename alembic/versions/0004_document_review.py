"""document review after account deletion

Cuando un usuario elimina su cuenta, sus documentos publicados en la base
compartida pasan a otro administrador y quedan pendientes de revisión:
- documents.pending_review: si espera revisión.
- documents.review_reason: de qué cuenta venía y cuándo se eliminó.

Revision ID: 0004_document_review
Revises: 0003_two_factor_hardening
Create Date: 2026-12-03

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = '0004_document_review'
down_revision: Union[str, Sequence[str], None] = '0003_two_factor_hardening'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("documents", sa.Column(
        "pending_review", sa.Boolean(), server_default=sa.text("0"), nullable=False))
    op.add_column("documents", sa.Column("review_reason", sa.String(length=255), nullable=True))


def downgrade() -> None:
    op.drop_column("documents", "review_reason")
    op.drop_column("documents", "pending_review")
