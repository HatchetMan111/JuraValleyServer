import asyncio

from app import chat, db


def test_execute_tool_unknown():
    res = asyncio.run(chat.execute_tool("gibt_es_nicht", {}))
    assert "error" in res


def test_session_helpers():
    sid = chat._ensure_session(None, "Erste Frage zu § 823 BGB")
    assert sid
    assert chat.list_sessions()[0]["id"] == sid
    db.execute(
        "INSERT INTO chat_messages(session_id, role, content, meta, created_at) VALUES (?, ?, ?, ?, ?)",
        (sid, "user", "Hallo", "{}", db.now_iso()),
    )
    data = chat.get_session(sid)
    assert data["session"]["title"].startswith("Erste Frage")
    assert data["messages"][0]["content"] == "Hallo"
    chat.delete_session(sid)
    assert chat.get_session(sid) is None


def test_tool_summary():
    text = chat._summarize_result("search_cases", {"count": 2})
    assert text.startswith("search_cases:")
    assert "count" in text
