"""Staff actions (core/staff.py) and the staff page."""

from datetime import date, datetime
from pathlib import Path

import pytest

from core import bot
from core import staff as S

NOW = datetime(2026, 11, 24, 11, 0)
NIGHT = datetime(2026, 11, 24, 22, 0)  # after hours: cases stay New (not routed)
ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture(autouse=True)
def offline_ai(monkeypatch):
    monkeypatch.setenv("AI_PROVIDER", "offline")


def new_case(conn, booking=True, now=NOW):
    """Create one case through the real chat flow. Returns case_id."""
    state = bot.new_state()
    if booking:
        bot.handle_message(conn, state, "I want to book a car", now)
        form = {"name": "Rahul Test", "mobile": "9876543210", "destination": "Jaipur",
                "travel_date": date(2026, 12, 10), "service_type": "Outstation trip", "consent": True}
    else:
        bot.handle_message(conn, state, "please call me", now)
        form = {"mobile": "9876543210", "consent": True}
    errors, _ = bot.submit_form(conn, state, form, now)
    assert errors == []
    return conn.execute("SELECT case_id FROM cases WHERE reference = ?", (state["reference"],)).fetchone()[0]


def staff_a(conn):
    return conn.execute("SELECT * FROM staff WHERE name = 'Staff A'").fetchone()


def status(conn, case_id):
    return conn.execute("SELECT status FROM cases WHERE case_id = ?", (case_id,)).fetchone()[0]


# ---------- Inbox ----------

def test_inbox_views_and_high_first(conn):
    low = new_case(conn, now=NIGHT)           # travel 10 Dec: Low
    complaint_state = bot.new_state()
    bot.handle_message(conn, complaint_state, "driver was rude", NIGHT)
    bot.submit_form(conn, complaint_state, {"mobile": "9811111111", "consent": True}, NIGHT)
    rows = S.inbox(conn, "New")
    assert [r["priority"] for r in rows] == ["High", "Low"]
    assert S.count_new(conn) == 2
    a = staff_a(conn)
    S.assign(conn, low, a["staff_id"], "Staff A", NOW)
    assert [r["case_id"] for r in S.inbox(conn, "Assigned to me", a["staff_id"])] == [low]
    assert S.count_new(conn) == 1


def test_waiting_text():
    assert S.waiting_text("2026-11-24 08:45:00", NOW) == "2 h 15 m"
    assert S.waiting_text("2026-11-22 10:00:00", NOW) == "2 d 1 h"


# ---------- Reply and note ----------

def test_H4_reply_on_ticket_thread_and_status(conn):
    case_id = new_case(conn, booking=False)
    a = staff_a(conn)
    S.send_reply(conn, case_id, "We will call you at 4 PM.", a["staff_id"], "Staff A", NOW)
    thread = [(m["sender"], m["text"]) for m in S.public_thread(conn, case_id)]
    assert thread[-1] == ("staff", "We will call you at 4 PM.")
    assert status(conn, case_id) == "Waiting for Customer"
    assert conn.execute("SELECT first_response_at FROM cases WHERE case_id=?", (case_id,)).fetchone()[0]


def test_H4c_nothing_sent_without_send(conn):
    case_id = new_case(conn, booking=False)
    # Staff typing without clicking Send never calls send_reply, so no staff message exists.
    assert not [m for m in S.public_thread(conn, case_id) if m["sender"] == "staff"]
    with pytest.raises(S.ActionError):
        S.send_reply(conn, case_id, "   ", 1, "Staff A", NOW)  # empty reply refused


def test_H5_internal_note_hidden_from_customer(conn):
    case_id = new_case(conn, booking=False)
    S.add_note(conn, case_id, "Customer sounds urgent", 1, "Staff A", NOW)
    _, _, messages, _, _ = S.case_detail(conn, case_id)
    assert any(m["internal"] for m in messages)                      # staff sees it
    assert all("urgent" not in m["text"] for m in S.public_thread(conn, case_id))  # customer does not


# ---------- Status, assignment, convert ----------

def test_assign_moves_new_to_assigned_and_logs(conn):
    case_id = new_case(conn, now=NIGHT)
    assert status(conn, case_id) == "New"
    S.assign(conn, case_id, staff_a(conn)["staff_id"], "Virender Yadav", NOW)
    assert status(conn, case_id) == "Assigned"
    actions = [r["action"] for r in conn.execute("SELECT action FROM activity_log WHERE case_id=?", (case_id,))]
    assert actions == ["created", "assign", "status"]


def test_resolve_sets_resolved_at(conn):
    case_id = new_case(conn)
    S.set_status(conn, case_id, "Resolved", "Staff A", NOW)
    assert conn.execute("SELECT resolved_at FROM cases WHERE case_id=?", (case_id,)).fetchone()[0]
    assert [r["case_id"] for r in S.inbox(conn, "Resolved")] == [case_id]


def test_convert_query_to_booking(conn):
    case_id = new_case(conn, booking=False)
    with pytest.raises(S.ActionError):
        S.set_quote(conn, case_id, 5000, "Staff A", NOW)   # no quote on a Query
    S.convert_to_booking(conn, case_id, "Staff A", NOW)
    S.set_quote(conn, case_id, 5000, "Staff A", NOW)
    assert conn.execute("SELECT type FROM cases WHERE case_id=?", (case_id,)).fetchone()[0] == "Booking"


# ---------- Quote, payments, booking stage ----------

def test_booking_confirmed_only_after_token(conn):
    case_id = new_case(conn)
    S.set_booking_stage(conn, case_id, "Contacted", "Staff A", NOW)
    S.set_quote(conn, case_id, 14350, "Staff A", NOW)
    S.set_booking_stage(conn, case_id, "Quote Sent", "Staff A", NOW)
    with pytest.raises(S.ActionError):
        S.set_booking_stage(conn, case_id, "Booking Confirmed", "Staff A", NOW)
    S.record_payment(conn, case_id, "token", "Staff A", NOW)
    S.set_booking_stage(conn, case_id, "Booking Confirmed", "Staff A", NOW)
    amounts = [tuple(r) for r in conn.execute("SELECT stage, amount, status FROM payments WHERE case_id=? ORDER BY payment_id", (case_id,))]
    assert amounts == [("token", 2870, "Paid"), ("pickup", 2870, "Due"), ("final", 8610, "Due")]


def test_quote_locked_after_payment(conn):
    case_id = new_case(conn)
    S.set_quote(conn, case_id, 10000, "Staff A", NOW)
    S.set_quote(conn, case_id, 12000, "Staff A", NOW)   # change allowed while nothing is paid
    S.record_payment(conn, case_id, "token", "Staff A", NOW)
    with pytest.raises(S.ActionError):
        S.set_quote(conn, case_id, 15000, "Staff A", NOW)


def test_cancel_before_trip_marks_token_refund(conn):
    case_id = new_case(conn)
    S.set_quote(conn, case_id, 14350, "Staff A", NOW)
    S.record_payment(conn, case_id, "token", "Staff A", NOW)
    S.set_booking_stage(conn, case_id, "Cancelled", "Staff A", NOW)
    token = conn.execute("SELECT status FROM payments WHERE case_id=? AND stage='token'", (case_id,)).fetchone()[0]
    assert token == "Refund due"
    S.mark_refunded(conn, case_id, "Staff A", NOW)


def test_cancel_after_pickup_no_auto_refund(conn):
    case_id = new_case(conn)
    S.set_quote(conn, case_id, 14350, "Staff A", NOW)
    S.record_payment(conn, case_id, "token", "Staff A", NOW)
    S.record_payment(conn, case_id, "pickup", "Staff A", NOW)
    S.set_booking_stage(conn, case_id, "Cancelled", "Staff A", NOW)
    token = conn.execute("SELECT status FROM payments WHERE case_id=? AND stage='token'", (case_id,)).fetchone()[0]
    assert token == "Paid"


# ---------- Staff page ----------

def _page(tmp_path, monkeypatch):
    import streamlit as st
    from streamlit.testing.v1 import AppTest
    import core.db
    st.cache_resource.clear()
    monkeypatch.setattr(core.db, "DB_PATH", tmp_path / "test.db")
    # app.py is the entrypoint, as on the server, so the staff pages can switch to each other
    return AppTest.from_file(str(ROOT / "app.py"), default_timeout=20).switch_page("pages/staff.py")


def test_H12_staff_page_blocked_without_passcode(tmp_path, monkeypatch):
    app = _page(tmp_path, monkeypatch).run()  # no passcodes in its secrets
    assert app.text_input[0].label == "Passcode"
    back = app.get("link_button")[0].proto  # login card links back to the live website
    assert back.label == "Back to website" and back.url.endswith("github.io/sourav-tours-site/")
    app.text_input[0].set_value("anything")
    app.button[0].click().run()
    assert "Wrong passcode" in app.error[0].value
    assert not app.dataframe  # no customer data shown


def test_staff_page_with_passcode_shows_case(tmp_path, monkeypatch):
    app = _page(tmp_path, monkeypatch)
    app.secrets["staff"] = {"passcodes": {"Staff A": "demo123", "Staff B": "b-pass"}}
    import core.db
    from core.db import get_conn, init_db
    from core.seed import seed_all
    c = get_conn()
    init_db(c)
    seed_all(c)
    new_case(c)
    app.run()
    app.text_input[0].set_value("wrong")
    app.button[0].click().run()
    assert app.error
    app.selectbox[0].set_value("Staff B")  # Staff A's passcode does not open Staff B's login
    app.text_input[0].set_value("demo123")
    app.button[0].click().run()
    assert app.error and not app.dataframe
    app.selectbox[0].set_value("Staff A")
    app.text_input[0].set_value("demo123")
    app.button[0].click().run()
    assert not app.exception
    assert app.session_state["staff_name"] == "Staff A"
    assert app.dataframe[0].value["Reference"].tolist() == ["STS-0001"]
    assert not app.text_area  # the case itself opens on its own page

    app.switch_page("pages/case.py")
    app.query_params["case"] = "STS-0001"
    app.run()
    assert not app.exception
    app.text_area[0].set_value("Hello, we have your enquiry.")
    next(b for b in app.button if b.label == "Send").click().run()
    assert not app.exception
    assert "Reply sent." in [s.value for s in app.success]
    staff_msgs = c.execute("SELECT text FROM messages WHERE sender='staff'").fetchall()
    assert [m[0] for m in staff_msgs] == ["Hello, we have your enquiry."]


def test_each_staff_member_has_their_own_passcode(monkeypatch):
    import streamlit as st
    from common import passcode_ok
    monkeypatch.setattr(st, "secrets", {"staff": {"passcodes": {
        "Staff A": "a-pass", "Staff B": "b-pass", "Virender Yadav": ""}}})
    assert passcode_ok("Staff A", "a-pass") and passcode_ok("Staff B", "b-pass")
    assert not passcode_ok("Staff A", "b-pass")        # someone else's passcode
    assert not passcode_ok("Virender Yadav", "")      # empty passcode = locked
    assert not passcode_ok("Nobody", "a-pass")         # name not in the list


def test_changed_passcode_works_without_restart(monkeypatch):
    import streamlit as st
    from common import load_settings, passcode_ok
    monkeypatch.setattr(st, "secrets", {"staff": {"passcodes": {"Staff A": "old"}}})
    load_settings()
    assert passcode_ok("Staff A", "old")
    monkeypatch.setattr(st, "secrets", {"staff": {"passcodes": {"Staff A": "new"}}})  # edited in Secrets
    assert passcode_ok("Staff A", "new") and not passcode_ok("Staff A", "old")


def test_no_passcodes_set_means_nobody_gets_in(monkeypatch):
    import streamlit as st
    from common import passcode_ok
    monkeypatch.setattr(st, "secrets", {"staff": {"passcode": "old single passcode"}})
    assert not passcode_ok("Staff A", "old single passcode")


def test_delete_customer_data_removes_case_contact_and_chat(conn):
    keep = new_case(conn)
    case = conn.execute("SELECT * FROM cases WHERE case_id = ?", (new_case(conn, booking=False),)).fetchone()
    ref = case["reference"]
    with pytest.raises(S.ActionError):
        S.delete_customer_data(conn, case["case_id"], "STS-9999", "Staff A", NOW)
    assert S.delete_customer_data(conn, case["case_id"], ref.lower(), "Staff A", NOW).startswith(ref)
    assert not conn.execute("SELECT 1 FROM cases WHERE reference = ?", (ref,)).fetchone()
    assert not conn.execute("SELECT 1 FROM contacts WHERE case_id = ?", (case["case_id"],)).fetchone()
    assert not conn.execute("SELECT 1 FROM messages WHERE conversation_id = ?", (case["conversation_id"],)).fetchone()
    assert conn.execute("SELECT 1 FROM cases WHERE case_id = ?", (keep,)).fetchone()  # other cases untouched
    log = conn.execute("SELECT * FROM activity_log WHERE action = 'delete'").fetchone()
    assert log["case_id"] is None and ref in log["new_value"]


def test_only_proprietor_reassigns_an_assigned_case(conn):
    case_id = new_case(conn, now=NIGHT)  # after hours: nobody has it yet
    a, b = staff_a(conn), conn.execute("SELECT * FROM staff WHERE name = 'Staff B'").fetchone()
    S.assign(conn, case_id, a["staff_id"], "Staff B", NOW)  # unassigned: any staff may assign
    with pytest.raises(S.ActionError):
        S.assign(conn, case_id, b["staff_id"], "Staff A", NOW)  # assigned: staff cannot move it
    S.assign(conn, case_id, b["staff_id"], "Virender Yadav", NOW)
    assert conn.execute("SELECT assigned_staff_id FROM cases WHERE case_id = ?", (case_id,)).fetchone()[0] == b["staff_id"]


def test_case_page_needs_login_and_a_real_case(tmp_path, monkeypatch):
    app = _page(tmp_path, monkeypatch)
    app.switch_page("pages/case.py")
    app.query_params["case"] = "STS-0001"
    app.run()  # not logged in: sent to the login card, no case shown
    assert not app.exception and app.text_input[0].label == "Passcode" and not app.text_area
    app.session_state["staff_name"] = "Staff A"
    app.switch_page("pages/case.py")
    app.query_params["case"] = "STS-9999"
    app.run()  # no such case: back on the inbox
    assert not app.exception and not app.text_area and app.metric


def test_inbox_select_mode_opens_no_case_and_asks_to_tick(tmp_path, monkeypatch):
    app = _page(tmp_path, monkeypatch)
    from core.db import get_conn, init_db
    from core.seed import seed_all
    c = get_conn()
    init_db(c)
    seed_all(c)
    new_case(c)
    app.session_state["staff_name"] = "Staff A"
    app.run()
    assert not app.exception and app.dataframe
    app.toggle(key="select_mode").set_value(True).run()
    assert not app.exception and app.dataframe
    assert "Tick the cases to download." in [c.value for c in app.caption]  # nothing ticked yet
