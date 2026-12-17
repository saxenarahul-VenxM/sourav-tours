"""Step 5: ticket page. Reference + mobile check, thread without internal notes, customer reply."""

from datetime import timedelta

import pytest

from core import bot, ticket
from core import staff as S
from tests.test_staff import NOW, ROOT, new_case


@pytest.fixture(autouse=True)
def offline_ai(monkeypatch):
    monkeypatch.setenv("AI_PROVIDER", "offline")


def find(conn, ref, who, tries=None):
    return ticket.find_case(conn, ref, who, [] if tries is None else tries, NOW)


def test_find_needs_matching_mobile(conn):
    new_case(conn)  # STS-0001, mobile 9876543210
    assert find(conn, "STS-0001", "+91 98765 43210")[0] is not None
    assert find(conn, "sts-0001", "9876543210")[0] is not None
    row, error = find(conn, "STS-0001", "9811111111")
    assert row is None and error == ticket.NOT_FOUND
    assert find(conn, "STS-0001", "")[0] is None


def test_find_by_email_for_email_only_case(conn):
    state = bot.new_state()
    bot.handle_message(conn, state, "please call me", NOW)
    bot.submit_form(conn, state, {"email": "Asha@Example.com", "consent": True}, NOW)
    assert find(conn, state["reference"], "asha@example.com")[0] is not None


def test_find_is_rate_limited(conn):
    new_case(conn)
    tries = []
    for _ in range(20):
        find(conn, "STS-0001", "9811111111", tries)
    row, error = find(conn, "STS-0001", "9876543210", tries)
    assert row is None and "Too many tries" in error


def test_thread_hides_internal_notes(conn):
    case_id = new_case(conn)
    S.add_note(conn, case_id, "SECRET margin note", 1, "Staff A", NOW)
    S.send_reply(conn, case_id, "Your quote is ready.", 1, "Staff A", NOW)
    texts = [m["text"] for m in S.public_thread(conn, case_id)]
    assert "Your quote is ready." in texts
    assert not any("SECRET" in t for t in texts)


def test_customer_reply_moves_waiting_to_in_progress(conn):
    case_id = new_case(conn)
    S.send_reply(conn, case_id, "Which date?", 1, "Staff A", NOW)
    assert ticket.customer_reply(conn, case_id, "10 December", [], NOW + timedelta(hours=1)) is None
    assert S.public_thread(conn, case_id)[-1]["text"] == "10 December"
    assert conn.execute("SELECT status FROM cases WHERE case_id=?", (case_id,)).fetchone()[0] == "In Progress"


def test_chat_message_after_handoff_moves_waiting_to_in_progress(conn):
    state = bot.new_state()
    bot.handle_message(conn, state, "please call me", NOW)
    bot.submit_form(conn, state, {"mobile": "9876543210", "consent": True}, NOW)
    case_id = conn.execute("SELECT case_id FROM cases WHERE reference = ?", (state["reference"],)).fetchone()[0]
    S.send_reply(conn, case_id, "Which date?", 1, "Staff A", NOW)
    bot.handle_message(conn, state, "10 December", NOW + timedelta(hours=1))
    assert conn.execute("SELECT status FROM cases WHERE case_id=?", (case_id,)).fetchone()[0] == "In Progress"


def test_customer_reply_limits(conn):
    case_id = new_case(conn)
    assert "500" in ticket.customer_reply(conn, case_id, "x" * 501, [], NOW)
    sent = [NOW] * 20
    assert "too many" in ticket.customer_reply(conn, case_id, "hello", sent, NOW)
    S.set_status(conn, case_id, "Closed", "Staff A", NOW)
    assert "closed" in ticket.customer_reply(conn, case_id, "hello", [], NOW)


def test_ticket_page_flow(tmp_path, monkeypatch):
    import streamlit as st
    from streamlit.testing.v1 import AppTest
    import core.db
    from core.db import get_conn, init_db
    from core.seed import seed_all
    st.cache_resource.clear()
    monkeypatch.setattr(core.db, "DB_PATH", tmp_path / "test.db")
    c = get_conn()
    init_db(c)
    seed_all(c)
    case_id = new_case(c)
    S.add_note(c, case_id, "SECRET note", 1, "Staff A", NOW)
    S.send_reply(c, case_id, "We have a Crysta for you.", 1, "Staff A", NOW)

    app = AppTest.from_file(str(ROOT / "pages" / "ticket.py"), default_timeout=20).run()
    app.text_input[0].set_value("STS-0001")
    app.text_input[1].set_value("9000000000")
    next(b for b in app.button if b.label == "Open ticket").click().run()
    assert ticket.NOT_FOUND in [e.value for e in app.error]

    app.text_input[1].set_value("9876543210")
    next(b for b in app.button if b.label == "Open ticket").click().run()
    assert not app.exception
    page_text = " ".join(str(getattr(e, "value", "")) for e in app.markdown)
    assert "We have a Crysta for you." in page_text and "SECRET" not in page_text

    app.text_area[0].set_value("Thanks, please confirm.")
    next(b for b in app.button if b.label == "Send reply").click().run()
    assert not app.exception
    assert any("Your reply is added" in s.value for s in app.success)
    assert c.execute("SELECT count(*) FROM messages WHERE text='Thanks, please confirm.'").fetchone()[0] == 1


def test_chat_page_links_to_ticket_page_after_handoff(tmp_path, monkeypatch):
    import streamlit as st
    from streamlit.testing.v1 import AppTest
    import core.db
    st.cache_resource.clear()
    monkeypatch.setattr(core.db, "DB_PATH", tmp_path / "test.db")
    app = AppTest.from_file(str(ROOT / "app.py"), default_timeout=20)
    state = bot.new_state()
    state["reference"] = "STS-0001"
    app.session_state["chat"] = state
    app.session_state["history"] = []
    app.session_state["rated"] = set()
    app.run()
    assert not app.exception
    assert "STS-0001" in app.info[0].value
