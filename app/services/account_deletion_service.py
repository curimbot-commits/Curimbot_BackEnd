"""
Borrado de cuentas de usuario y destino de sus documentos.

Regla de negocio:
- Documentos privados (is_public = 0): son del usuario; se eliminan con la
  cuenta, incluidos sus fragmentos en el índice del asistente.
- Documentos publicados en la base compartida (is_public = 1, los que sube un
  administrador): son de la empresa; pasan a otro administrador activo y quedan
  pendientes de revisión, para que el personal decida qué hacer con ellos.
"""

import logging
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Optional

from sqlalchemy.orm import Session

from app.models.auth_models import Role, User
from app.models.document_models import Document

logger = logging.getLogger(__name__)


class NoHeirAdminError(Exception):
    """No hay otro administrador activo que reciba los documentos compartidos."""


@dataclass
class AccountDeletionResult:
    deleted_documents: int
    documents_for_review: int


def _heir_admin(db: Session, leaving: User, preferred: Optional[User]) -> Optional[User]:
    if preferred is not None and preferred.id != leaving.id and preferred.is_active:
        return preferred
    return (
        db.query(User)
        .join(Role, User.role_id == Role.id)
        .filter(Role.name == "admin", User.is_active.is_(True), User.id != leaving.id)
        .order_by(User.id)
        .first()
    )


def delete_account(db: Session, user: User, heir: Optional[User] = None) -> AccountDeletionResult:
    """
    Elimina la cuenta y aplica la regla de documentos.

    Args:
        db: Sesión de base de datos. Se hace commit al terminar.
        user: Cuenta que se elimina.
        heir: Administrador preferido para recibir los documentos compartidos
            (el admin que hace el borrado). Si no sirve, se usa otro admin activo.

    Raises:
        NoHeirAdminError: Si la cuenta tiene documentos compartidos o es la de
            un administrador y no queda ningún otro administrador activo.
    """
    docs = db.query(Document).filter(Document.uploaded_by == user.id).all()
    shared = [d for d in docs if d.is_public == 1]
    private_ids = [d.id for d in docs if d.is_public != 1]

    heir_admin = _heir_admin(db, user, heir)
    if heir_admin is None and (shared or user.role.name == "admin"):
        raise NoHeirAdminError("No hay otro administrador activo")

    reason = f"Cuenta {user.email} eliminada el {datetime.now(timezone.utc):%Y-%m-%d}"
    try:
        for doc in shared:
            # Asignar la relación (no solo la columna) saca el documento de
            # user.documents, cuyo cascade lo borraría junto con la cuenta.
            doc.owner = heir_admin
            doc.pending_review = True
            doc.review_reason = reason
        db.flush()
        db.delete(user)  # cascade: documentos privados, sesiones, preferencias…
        db.commit()
    except Exception:
        db.rollback()
        raise

    # Quitar del índice los fragmentos de sus documentos privados y vaciar las
    # cachés de respuestas, que guardan preguntas y respuestas de la cuenta.
    # Los documentos ya no existen y la búsqueda filtra por documentos
    # existentes; si la limpieza falla, solo se registra.
    try:
        from app.services.Curim.Curim_service import get_curim_service
        curim = get_curim_service()
        for doc_id in private_ids:
            curim.rag_engine.delete_document_chunks(doc_id)
        curim.clear_all_cache()
    except Exception as exc:
        logger.warning("No se pudo limpiar el índice de la cuenta eliminada: %s", exc)

    logger.info(
        "Cuenta %s eliminada: %d documentos borrados, %d a revisión",
        user.id, len(private_ids), len(shared),
    )
    return AccountDeletionResult(len(private_ids), len(shared))
