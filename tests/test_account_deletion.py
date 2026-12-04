"""
Borrado de cuentas: los documentos privados del usuario se eliminan con la
cuenta; los publicados en la base compartida (los que sube un admin) pasan a
otro administrador y quedan pendientes de revisión.
"""

import pytest
from langchain_chroma import Chroma
from sqlalchemy import func

from app.api.v1.routes import assistant
from app.models.auth_models import Role, User
from app.models.models import Document
from tests.conftest import TEST_PASSWORD, login
from tests.test_documents_access import _as

engine = assistant.Curim_service.rag_engine
TEXT = "La poliza Horizonte cubre hospitalizacion con un deducible de 1500 dolares por evento. "


@pytest.fixture(autouse=True)
def temp_index(tmp_path, monkeypatch):
    monkeypatch.setattr(engine, "vectorstore", Chroma(
        persist_directory=str(tmp_path), embedding_function=engine.embeddings,
        collection_metadata={"hnsw:space": "cosine"}))


@pytest.fixture(autouse=True)
def remove_created_documents(db):
    """Los documentos compartidos sobreviven al borrado de la cuenta: se quitan al
    terminar para no competir en las búsquedas de otros tests."""
    db.rollback()
    last_id = db.query(func.max(Document.id)).scalar() or 0
    yield
    db.rollback()
    db.query(Document).filter(Document.id > last_id).delete(synchronize_session=False)
    db.commit()


def _upload(client, user, name="poliza.txt"):
    r = _as(client, user).post("/documents/upload",
                               files=[("files", (name, TEXT.encode(), "text/plain"))])
    assert r.status_code == 201, r.text
    return r.json()["successful_uploads"][0]["id"]


def _chunks(doc_id):
    return engine.vectorstore.get(where={"document_id": doc_id})["ids"]


def _delete_own(client, user, **body):
    _as(client, user)
    return client.post("/auth/account/delete", json=body or {"password": TEST_PASSWORD})


def _doc(db, doc_id):
    db.rollback()
    return db.get(Document, doc_id)


def test_user_deletes_own_account_and_private_documents(client, make_user, db):
    user = make_user()
    uid, email = user.id, user.email
    doc_id = _upload(client, user)
    assert _chunks(doc_id)

    assert client.get("/auth/me").json()["has_password"] is True
    r = _delete_own(client, user)
    assert r.status_code == 200, r.text
    assert r.json()["deleted_documents"] == 1
    assert r.json()["documents_for_review"] == 0

    assert _doc(db, doc_id) is None
    assert _chunks(doc_id) == []
    assert db.get(User, uid) is None
    assert client.get("/auth/me").status_code == 401
    client.cookies.clear()
    assert login(client, email).status_code == 401


def test_wrong_password_keeps_account(client, make_user, db):
    user = make_user()
    r = _delete_own(client, user, password="no-es-la-clave")
    assert r.status_code == 400
    db.rollback()
    assert db.get(User, user.id) is not None


def test_oauth_user_confirms_with_email(client, make_user, db):
    user = make_user()
    _as(client, user)
    user.provider, user.provider_id, user.password_hash = "google", "g-123", "OAUTH_NO_PASSWORD"
    db.commit()
    uid, email = user.id, user.email

    assert client.post("/auth/account/delete", json={"confirm_email": "otro@test.local"}).status_code == 400
    assert client.get("/auth/me").json()["has_password"] is False
    r = client.post("/auth/account/delete", json={"confirm_email": email.upper()})
    assert r.status_code == 200, r.text
    db.rollback()
    assert db.get(User, uid) is None


def test_admin_shared_documents_go_to_review(client, make_user, db):
    make_user("admin")  # heredero disponible
    leaving = make_user("admin")
    lid, lemail = leaving.id, leaving.email
    doc_id = _upload(client, leaving)

    r = _delete_own(client, leaving)
    assert r.status_code == 200, r.text
    assert r.json() == {"message": r.json()["message"], "deleted_documents": 0, "documents_for_review": 1}

    doc = _doc(db, doc_id)
    assert doc is not None and doc.is_public == 1
    assert doc.pending_review is True
    assert lemail in doc.review_reason
    heir = db.get(User, doc.uploaded_by)
    assert heir.role.name == "admin" and heir.is_active and heir.id != lid
    assert _chunks(doc_id)  # sigue disponible para el asistente

    reader = make_user()
    items = _as(client, reader).get("/documents/", params={"limit": 100}).json()["items"]
    assert any(d["id"] == doc_id for d in items)


def test_last_admin_cannot_delete_own_account(client, make_user, db):
    admin = make_user("admin")
    role_id = db.query(Role).filter(Role.name == "admin").one().id
    others = db.query(User).filter(User.role_id == role_id, User.id != admin.id,
                                   User.is_active.is_(True)).all()
    for other in others:
        other.is_active = False
    db.commit()
    try:
        r = _delete_own(client, admin)
        assert r.status_code == 409, r.text
        db.rollback()
        assert db.get(User, admin.id) is not None
    finally:
        for other in others:
            db.merge(other).is_active = True
        db.commit()


def test_admin_deleting_user_applies_same_rule(client, make_user, db):
    admin = make_user("admin")
    user = make_user()
    other_admin = make_user("admin")
    private_id = _upload(client, user)
    shared_id = _upload(client, other_admin, "manual.txt")

    c = _as(client, admin)
    assert c.delete(f"/auth/users/{user.id}").status_code == 204
    assert c.delete(f"/auth/users/{other_admin.id}").status_code == 204

    assert _doc(db, private_id) is None and _chunks(private_id) == []
    shared = _doc(db, shared_id)
    assert shared.uploaded_by == admin.id and shared.pending_review is True


def test_admin_marks_document_reviewed(client, make_user, db):
    make_user("admin")
    leaving = make_user("admin")
    lemail = leaving.email
    doc_id = _upload(client, leaving)
    assert _delete_own(client, leaving).status_code == 200

    item = next(d for d in _as(client, make_user("admin")).get("/documents/", params={"limit": 100}).json()["items"]
                if d["id"] == doc_id)
    assert item["pending_review"] is True and lemail in item["review_reason"]

    assert _as(client, make_user()).post(f"/documents/{doc_id}/reviewed").status_code == 403
    r = _as(client, make_user("admin")).post(f"/documents/{doc_id}/reviewed")
    assert r.status_code == 200, r.text
    doc = _doc(db, doc_id)
    assert doc.pending_review is False and doc.review_reason is None



def test_user_with_audit_logs_can_delete_account(client, make_user, db):
    from app.enums.enums import LogAction
    from app.models.preference_models import Log
    user = make_user()
    uid = user.id
    db.add(Log(user_id=uid, action=LogAction.two_factor_enabled, detail="2FA activado"))
    db.commit()

    r = _delete_own(client, user)
    assert r.status_code == 200, r.text
    db.rollback()
    assert db.get(User, uid) is None
    assert db.query(Log).filter(Log.user_id == uid).count() == 0
