"""Saved AI chat history: save, list, reopen, continue, delete, and privacy."""

import uuid

import pytest
from fastapi.testclient import TestClient

from database.database import SessionLocal
from main import app
from models.chat import ChatConversation, ChatMessageRow
from services import llm_service
from utils.config import settings


class EchoClient:
    def explain(self, prompt, system_prompt):  # pragma: no cover - not used here
        raise AssertionError("no diagnosis in these tests")

    def chat(self, messages, system_prompt):
        return f"answer to: {messages[-1]['content']}"


@pytest.fixture
def api(monkeypatch, firebase):
    monkeypatch.setattr(settings, "rag_enabled", False)
    monkeypatch.setattr(settings, "beta_all_pro", True)
    monkeypatch.setattr(settings, "ai_chat_daily_limit", 100)
    monkeypatch.setattr(settings, "ai_chat_per_minute", 100)
    monkeypatch.setattr(llm_service, "get_llm_client", lambda: EchoClient())
    with TestClient(app) as client:
        client.firebase = firebase
        yield client


def _user(api, uid=None) -> dict:
    kwargs = {"email": f"u-{uuid.uuid4().hex[:8]}@example.com"}
    if uid:
        kwargs["uid"] = uid
    return api.firebase.headers(**kwargs)


def _ask(api, headers, text, history=(), **extra):
    body = {"messages": [*history, {"role": "user", "content": text}], **extra}
    response = api.post("/chat/", headers=headers, json=body)
    assert response.status_code == 200, response.text
    return response.json()


def test_a_saved_chat_can_be_listed_reopened_and_continued(api):
    headers = _user(api)
    first = _ask(api, headers, "Why is my  check engine\nlight on?", save=True)
    cid = first["conversation_id"]
    assert cid

    history = [
        {"role": "user", "content": "Why is my  check engine\nlight on?"},
        {"role": "assistant", "content": first["reply"]},
    ]
    second = _ask(api, headers, "Is it safe to drive?", history=history, save=True, conversation_id=cid)
    assert second["conversation_id"] == cid

    listed = api.get("/chat/conversations", headers=headers).json()
    assert [c["id"] for c in listed] == [cid]
    assert listed[0]["title"] == "Why is my check engine light on?"
    assert listed[0]["message_count"] == 4

    opened = api.get(f"/chat/conversations/{cid}", headers=headers).json()
    assert [(m["role"], m["content"]) for m in opened["messages"]] == [
        ("user", "Why is my  check engine\nlight on?"),
        ("assistant", "answer to: Why is my  check engine\nlight on?"),
        ("user", "Is it safe to drive?"),
        ("assistant", "answer to: Is it safe to drive?"),
    ]


def test_newest_conversation_is_listed_first(api):
    headers = _user(api)
    older = _ask(api, headers, "first chat", save=True)["conversation_id"]
    newer = _ask(api, headers, "second chat", save=True)["conversation_id"]
    assert [c["id"] for c in api.get("/chat/conversations", headers=headers).json()] == [newer, older]

    # Continuing the older one moves it back to the top.
    _ask(api, headers, "more", save=True, conversation_id=older)
    assert api.get("/chat/conversations", headers=headers).json()[0]["id"] == older


def test_old_app_versions_are_not_saved(api):
    headers = _user(api)
    reply = _ask(api, headers, "hello")
    assert reply["conversation_id"] is None
    assert api.get("/chat/conversations", headers=headers).json() == []


def test_long_titles_are_shortened(api):
    headers = _user(api)
    _ask(api, headers, "word " * 60, save=True)
    title = api.get("/chat/conversations", headers=headers).json()[0]["title"]
    assert len(title) <= 80
    assert title.endswith("\u2026")


def test_other_peoples_chats_stay_private(api):
    owner = _user(api)
    cid = _ask(api, owner, "my car", save=True)["conversation_id"]
    stranger = _user(api)

    assert api.get(f"/chat/conversations/{cid}", headers=stranger).status_code == 404
    assert api.delete(f"/chat/conversations/{cid}", headers=stranger).status_code == 404
    response = api.post(
        "/chat/", headers=stranger, json={"messages": [{"role": "user", "content": "x"}], "conversation_id": cid}
    )
    assert response.status_code == 404
    assert api.get("/chat/conversations", headers=stranger).json() == []
    # The owner's chat is untouched.
    assert api.get(f"/chat/conversations/{cid}", headers=owner).json()["messages"][0]["content"] == "my car"


def test_deleting_a_conversation_removes_its_messages(api):
    headers = _user(api)
    cid = _ask(api, headers, "delete me", save=True)["conversation_id"]
    assert api.delete(f"/chat/conversations/{cid}", headers=headers).status_code == 204
    assert api.get(f"/chat/conversations/{cid}", headers=headers).status_code == 404
    with SessionLocal() as db:
        assert db.query(ChatMessageRow).filter(ChatMessageRow.conversation_id == uuid.UUID(cid)).count() == 0


def test_history_stays_readable_without_pro(api, monkeypatch):
    headers = _user(api)
    cid = _ask(api, headers, "while on Pro", save=True)["conversation_id"]
    monkeypatch.setattr(settings, "beta_all_pro", False)
    assert api.get("/chat/conversations", headers=headers).status_code == 200
    assert api.get(f"/chat/conversations/{cid}", headers=headers).status_code == 200
    assert api.delete(f"/chat/conversations/{cid}", headers=headers).status_code == 204


def test_deleting_the_account_deletes_its_chats(api):
    headers = _user(api, uid="uid-chatty")
    cid = uuid.UUID(_ask(api, headers, "goodbye", save=True)["conversation_id"])
    assert api.delete("/auth/me", headers=headers).status_code == 204
    with SessionLocal() as db:
        assert db.get(ChatConversation, cid) is None
        assert db.query(ChatMessageRow).filter(ChatMessageRow.conversation_id == cid).count() == 0


def test_unknown_conversation_is_404(api):
    headers = _user(api)
    assert api.get(f"/chat/conversations/{uuid.uuid4()}", headers=headers).status_code == 404
