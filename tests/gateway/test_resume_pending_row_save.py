"""AfterShip fork #35: resume_pending marks persist one routing row, not the whole index."""
from __future__ import annotations

import json

from gateway.config import GatewayConfig, Platform
from gateway.session import SessionSource, SessionStore


def _make_store(tmp_path, monkeypatch) -> SessionStore:
    import hermes_constants

    monkeypatch.setattr(hermes_constants, "get_hermes_home", lambda: tmp_path)
    return SessionStore(sessions_dir=tmp_path / "sessions", config=GatewayConfig())


def _source(user_id: str) -> SessionSource:
    return SessionSource(platform=Platform.LOCAL, chat_id=f"cli-{user_id}", chat_name="CLI",
                         chat_type="dm", user_id=user_id)


def _row(store: SessionStore, key: str) -> dict:
    rows = store.persistence.routing.load_routing_entries(routing_scope=store._routing_scope())
    return json.loads(rows[key])


def test_mark_and_clear_skip_the_full_rewrite(tmp_path, monkeypatch):
    store = _make_store(tmp_path, monkeypatch)
    entries = [store.get_or_create_session(_source(f"u{i}")) for i in range(3)]
    full_writes = []
    original = store._persist_routing_data
    monkeypatch.setattr(store, "_persist_routing_data",
                        lambda data, gen: full_writes.append(gen) or original(data, gen))

    for entry in entries:
        assert store.mark_resume_pending(entry.session_key, "shutdown_timeout")
    assert store.clear_resume_pending(entries[0].session_key)

    assert full_writes == []
    assert _row(store, entries[0].session_key)["resume_pending"] is False
    assert _row(store, entries[1].session_key)["resume_pending"] is True
    assert _row(store, entries[1].session_key)["resume_reason"] == "shutdown_timeout"
    store.close_all_db_handles()


def test_mark_is_seen_by_the_next_process(tmp_path, monkeypatch):
    store = _make_store(tmp_path, monkeypatch)
    entry = store.get_or_create_session(_source("u1"))
    assert store.mark_resume_pending(entry.session_key, "restart_timeout")
    store.close_all_db_handles()

    reborn = _make_store(tmp_path, monkeypatch)
    reborn._ensure_loaded()
    loaded = reborn._entries[entry.session_key]
    assert loaded.resume_pending is True
    assert loaded.resume_reason == "restart_timeout"
    assert loaded.session_id == entry.session_id
    reborn.close_all_db_handles()


def test_suspended_session_is_not_marked(tmp_path, monkeypatch):
    store = _make_store(tmp_path, monkeypatch)
    entry = store.get_or_create_session(_source("u1"))
    assert store.suspend_session(entry.session_key)
    assert store.mark_resume_pending(entry.session_key) is False
    store.close_all_db_handles()
