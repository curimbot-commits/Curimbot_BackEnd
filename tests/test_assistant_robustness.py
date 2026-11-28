"""Historial, caché semántica, carga de documentos y errores de Gemini."""

import httpx
import pytest
from google.genai import errors as genai_errors
from sqlalchemy import inspect

from app.api.v1.routes import assistant
from app.services.Curim.Curim_service import accessible_documents
from app.services.Curim.semantic_cache import SemanticCache
from tests.test_assistant_history import _ask, _login
from tests.test_documents_access import _make_doc

service = assistant.Curim_service
engine = service.rag_engine


@pytest.fixture
def answered(client, make_user, monkeypatch):
    monkeypatch.setattr(engine, "query", lambda question, documents: ("R", 0.9, [1], []))
    monkeypatch.setattr(engine, "rewrite_question", lambda question, history: question)
    user = make_user()
    _login(client, user)
    return user


# ── Historial ────────────────────────────────────────────────

def test_history_lists_conversations(client, answered):
    conv = _ask(client, "primera pregunta")["conversation_id"]
    r = client.get("/assistant/history")
    assert r.status_code == 200, r.text
    assert r.json()[0]["conversation_id"] == conv
    assert r.json()[0]["message_count"] == 2


def test_history_of_one_conversation_has_its_messages(client, answered):
    conv = _ask(client, "primera pregunta")["conversation_id"]
    r = client.get("/assistant/history", params={"conversation_id": conv})
    assert r.status_code == 200, r.text
    assert [(m["role"], m["content"]) for m in r.json()] == [("user", "primera pregunta"), ("assistant", "R")]


def test_history_of_another_user_is_empty(client, answered, make_user):
    conv = _ask(client, "dato privado")["conversation_id"]
    _login(client, make_user())
    assert client.get("/assistant/history", params={"conversation_id": conv}).json() == []


# ── Caché semántica ──────────────────────────────────────────

@pytest.fixture
def cache(tmp_path, monkeypatch):
    c = SemanticCache(embedding_model=engine.embeddings)
    monkeypatch.setattr(c, "cache_file", str(tmp_path / "cache.json"))
    c.cache = {}
    c.set(user_id=1, question="¿Cuál es el deducible del plan Oro?", answer="500", confidence=.9, sources=[1])
    return c


@pytest.mark.parametrize("question", [
    "¿Cuál es el deducible del plan Plata?",
    "¿Cuál es el deducible del plan Oro 2?",
    "¿Cuál es la prima del plan Oro?",
])
def test_similar_question_about_something_else_is_not_reused(cache, question):
    assert cache.get(1, question) is None


@pytest.mark.parametrize("question", [
    "cual es el deducible del plan oro",
    "¿Cuál es el deducible para el plan Oro?",
])
def test_same_question_written_differently_is_reused(cache, question):
    assert cache.get(1, question)["answer"] == "500"


def test_cache_keeps_a_bounded_number_of_entries(cache, monkeypatch):
    monkeypatch.setattr(SemanticCache, "MAX_ENTRIES", 3)
    for i in range(5):
        cache.set(user_id=1, question=f"pregunta {i}", answer=str(i), confidence=.9, sources=[])
    assert len(cache.cache) == 3
    assert cache.get(1, "pregunta 4")["answer"] == "4"


# ── Documentos para el asistente ─────────────────────────────

def test_assistant_documents_do_not_load_the_encrypted_file(db, make_user):
    user = make_user()
    doc = _make_doc(db, user, is_public=0)
    db.expire_all()
    found = [d for d in accessible_documents(db, user.id) if d.id == doc.id][0]
    assert "blob_enc" in inspect(found).unloaded
    assert found.text  # el texto sí se necesita (voz)


# ── Gemini no disponible ─────────────────────────────────────

@pytest.mark.parametrize("error", [
    genai_errors.APIError(503, {"error": {"message": "overloaded"}}),
    httpx.ReadTimeout("timeout"),
], ids=["saturado", "timeout"])
def test_unavailable_model_gives_a_clear_temporary_error(client, make_user, monkeypatch, error):
    def fail(question, documents):
        raise error

    monkeypatch.setattr(engine, "query", fail)
    _login(client, make_user())
    r = client.post("/assistant/query", json={"question": "¿deducible?", "use_cache": False})
    assert r.status_code == 503
    assert "intenta" in r.json()["detail"].lower()


def test_other_errors_stay_internal(client, make_user, monkeypatch):
    def fail(question, documents):
        raise ValueError("bug")

    monkeypatch.setattr(engine, "query", fail)
    _login(client, make_user())
    r = client.post("/assistant/query", json={"question": "¿deducible?", "use_cache": False})
    assert r.status_code == 500
