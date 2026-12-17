"""Step 7: canned replies, summary metrics, feedback summary, and the two staff pages."""

from datetime import timedelta

import pytest

from core import bot, cases, reports
from core import staff as S
from core.seed import seed_all
from tests.test_staff import NOW, ROOT, new_case


@pytest.fixture(autouse=True)
def offline_ai(monkeypatch):
    monkeypatch.setenv("AI_PROVIDER", "offline")


def test_canned_replies_seeded_from_faq_once(conn):
    rows = reports.canned_replies(conn)
    assert len(rows) == 8
    faq = conn.execute("SELECT answer FROM faqs WHERE question = 'How do I confirm my booking?'").fetchone()[0]
    assert faq in [r["text"] for r in rows]
    seed_all(conn)  # running the seed again adds no duplicates
    assert len(reports.canned_replies(conn)) == 8


def test_add_canned_reply(conn):
    reports.add_canned_reply(conn, "Call back", "We will call you shortly.")
    assert "Call back" in [r["title"] for r in reports.canned_replies(conn)]
    with pytest.raises(S.ActionError):
        reports.add_canned_reply(conn, "", "text")


def test_summary_numbers(conn):
    a = new_case(conn)
    new_case(conn, booking=False)
    S.send_reply(conn, a, "Hi", 1, "Staff A", NOW + timedelta(minutes=30))
    S.set_quote(conn, a, 10000, "Staff A", NOW)
    S.record_payment(conn, a, "token", "Staff A", NOW)
    S.set_booking_stage(conn, a, "Booking Confirmed", "Staff A", NOW)
    s = reports.summary(conn)
    assert s["total"] == 2 and s["open"] == 2 and s["confirmed"] == 1
    assert s["avg_first_reply_min"] == 30
    assert s["by_type"] == {"Booking": 1, "Query": 1}
    assert s["by_reason"]["Customer asked for a person"] == 1
    assert s["handed_over"] == 2


def test_summary_empty_database(conn):
    s = reports.summary(conn)
    assert s["total"] == 0 and s["avg_first_reply_min"] is None
    f = reports.feedback_summary(conn)
    assert (f["up"], f["down"], f["up_percent"]) == (0, 0, None)


def test_feedback_summary(conn):
    state = bot.new_state()
    [r1] = bot.handle_message(conn, state, "Which payment methods do you accept?", NOW)
    [r2] = bot.handle_message(conn, state, "Is there a minimum daily km?", NOW)
    cases.save_feedback(conn, r1["id"], "up", NOW)
    cases.save_feedback(conn, r2["id"], "down", NOW)
    f = reports.feedback_summary(conn)
    assert (f["up"], f["down"], f["up_percent"]) == (1, 1, 50)
    assert f["recent_down"][0]["text"] == r2["text"]


def _app(tmp_path, monkeypatch, page):
    import streamlit as st
    from streamlit.testing.v1 import AppTest
    import core.db
    from core.db import get_conn, init_db
    st.cache_resource.clear()
    monkeypatch.setattr(core.db, "DB_PATH", tmp_path / "test.db")
    c = get_conn()
    init_db(c)
    seed_all(c)
    # app.py is the entrypoint, as on the server, so the staff pages can switch to each other
    return c, AppTest.from_file(str(ROOT / "app.py"), default_timeout=20).switch_page(f"pages/{page}")


def test_summary_page_locked_without_passcode(tmp_path, monkeypatch):
    _, app = _app(tmp_path, monkeypatch, "summary.py")
    app.run()
    assert not app.exception and "passcode" in app.warning[0].value
    assert not app.metric


def test_summary_page_with_login(tmp_path, monkeypatch):
    c, app = _app(tmp_path, monkeypatch, "summary.py")
    new_case(c)
    app.session_state["staff_name"] = "Staff A"
    app.run()
    assert not app.exception
    assert app.metric[0].value == "1"


def test_case_page_canned_reply_fills_box_but_sends_nothing(tmp_path, monkeypatch):
    c, app = _app(tmp_path, monkeypatch, "case.py")
    new_case(c)
    app.session_state["staff_name"] = "Staff A"
    app.query_params["case"] = "STS-0001"
    app.run()
    pick = next(s for s in app.selectbox if s.label == "Canned reply")
    pick.set_value("Payment methods").run()
    assert not app.exception
    box = next(t for t in app.text_area if t.key == "reply_text")
    assert box.value == "We accept UPI, bank transfers, cash and cards."
    assert c.execute("SELECT count(*) FROM messages WHERE sender='staff'").fetchone()[0] == 0
    next(b for b in app.button if b.label == "Send").click().run()
    assert c.execute("SELECT text FROM messages WHERE sender='staff'").fetchone()[0] == box.value


def test_new_cases_by_day(conn):
    new_case(conn)
    new_case(conn, booking=False, now=NOW - timedelta(days=2))
    days = reports.new_cases_by_day(conn, NOW.date(), days=3)
    assert days == [("2026-11-22", 1), ("2026-11-23", 0), ("2026-11-24", 1)]
    assert reports.new_cases_by_day(conn, NOW.date() - timedelta(days=5), days=2) == [("2026-11-18", 0), ("2026-11-19", 0)]


def test_case_page_resolve_and_delete(tmp_path, monkeypatch):
    c, app = _app(tmp_path, monkeypatch, "case.py")
    ref = c.execute("SELECT reference FROM cases WHERE case_id = ?", (new_case(c),)).fetchone()[0]
    app.session_state["staff_name"] = "Staff A"
    app.query_params["case"] = ref
    app.run()
    assert not any(s.label == "Assigned to" for s in app.selectbox)  # auto-assigned: Staff A cannot move it
    next(b for b in app.button if b.label == "Mark resolved").click().run()
    assert not app.exception
    assert c.execute("SELECT status FROM cases").fetchone()[0] == "Resolved"
    app.text_input(key=f"delete-{ref}").input("wrong")
    next(b for b in app.button if b.label == "Delete for good").click().run()
    assert c.execute("SELECT count(*) FROM cases").fetchone()[0] == 1  # wrong reference: nothing deleted
    app.text_input(key=f"delete-{ref}").input(ref)
    next(b for b in app.button if b.label == "Delete for good").click().run()
    assert not app.exception
    assert c.execute("SELECT count(*) FROM cases").fetchone()[0] == 0
    assert c.execute("SELECT count(*) FROM contacts").fetchone()[0] == 0
    assert any("Inbox and cases" in str(h.proto) for h in app.get("html"))  # the case is gone: back on the inbox
