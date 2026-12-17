"""Staff case page (/case?case=STS-0001): one case with its conversation, reply, status, payments and history.
Opened from a row in the staff dashboard inbox. Needs a staff login first. Same website look (staff_ui.py)."""

import streamlit as st

import staff_ui as ui
from common import start
from core import reports
from core import staff as S
from core.cases import now_ist
from core.fare import format_rupees

st.set_page_config(page_title="Case", page_icon=":material/folder_open:", layout="wide",
                   initial_sidebar_state="collapsed")
conn = start()
ss = st.session_state
ui.apply_style()

# Badge colours always come with a text label, so meaning never depends on colour alone.
STATUS_BADGE = {"New": "blue", "Assigned": "violet", "In Progress": "orange",
                "Waiting for Customer": "yellow", "Resolved": "green", "Closed": "gray"}
PRIORITY_BADGE = {"High": "red", "Medium": "orange", "Low": "gray"}
PAYMENT_BADGE = {"Due": "gray", "Paid": "green", "Refund due": "orange", "Refunded": "blue"}

ref = (st.query_params.get("case") or "").upper()
row = conn.execute("SELECT case_id FROM cases WHERE reference = ?", (ref,)).fetchone() if ref else None
if not ss.get("staff_name") or row is None:  # not logged in, or the case is gone (deleted): back to the inbox
    st.switch_page("pages/staff.py")
case_id = row["case_id"]

team = S.staff_list(conn)
me = next(s for s in team if s["name"] == ss.staff_name)  # who logged in; replies and logs use this name
tools = ui.nav_bar(f"Case {ref}")
with tools:
    # switch_page keeps the session (and the passcode login); a plain link would reload and lock it.
    if st.button("Back to inbox", icon=":material/arrow_back:", type="primary"):
        st.switch_page("pages/staff.py")
    if st.button("Lock", icon=":material/lock:"):
        del ss.staff_name
        st.switch_page("pages/staff.py")

# Messages from the last action survive one rerun.
for kind, text in ss.pop("flash", []):
    (st.success if kind == "ok" else st.error)(text)


def run(action, *args, ok="Saved."):
    """Run a staff action, then rerun the page. Business-rule errors are shown, not crashed on."""
    try:
        result = action(conn, *args)
    except (S.ActionError, ValueError) as exc:
        ss.flash = [("err", str(exc))]
    else:
        # An action may return its own message (send_reply reports the email result).
        ss.flash = [("ok", result if isinstance(result, str) else ok)]
    st.rerun()


case, contact, messages, payments, log = S.case_detail(conn, case_id)
now = now_ist()

ui.section_title("Case details", "Case", ref)
with ui.card("case-head"):
    badges = st.container(horizontal=True, vertical_alignment="center")
    actions = st.container(horizontal=True, vertical_alignment="bottom")

with badges:
    st.badge(case["status"], color=STATUS_BADGE[case["status"]], icon=":material/radio_button_checked:")
    st.badge(f"{case['priority']} priority", color=PRIORITY_BADGE[case["priority"]], icon=":material/flag:")
    st.badge(case["type"], color="primary", icon=":material/category:")
    if case["booking_stage"]:
        st.badge(case["booking_stage"], color="green", icon=":material/event_available:")
    for label, on, color, icon in (("After hours", case["after_hours"], "gray", ":material/bedtime:"),
                                   ("Duplicate mobile", case["duplicate_flag"], "orange", ":material/content_copy:"),
                                   ("System error", case["system_flag"], "red", ":material/error:")):
        if on:
            st.badge(label, color=color, icon=icon)

with actions:  # everyday actions at the top, so a case can be handled without scrolling
    status = st.selectbox("Status", S.CASE_STATUSES, index=S.CASE_STATUSES.index(case["status"]), width=220)
    if st.button("Save", key="save_status"):
        run(S.set_status, case_id, status, me["name"], now)
    current = next((i for i, s in enumerate(team) if s["staff_id"] == case["assigned_staff_id"]), None)
    if current is None or me["role"] == "proprietor":  # once a case has an owner, only the proprietor moves it
        who = st.selectbox("Assigned to", [s["name"] for s in team], index=current, placeholder="Not assigned",
                           width=220)
        if st.button("Save", key="save_assign") and who:
            run(S.assign, case_id, next(s["staff_id"] for s in team if s["name"] == who), me["name"], now)
    else:
        st.badge(f"Assigned to {team[current]['name']}", icon=":material/assignment_ind:", color="gray")
    if case["type"] == "Query" and st.button("Convert to booking", icon=":material/swap_horiz:"):
        run(S.convert_to_booking, case_id, me["name"], now)
    if case["status"] not in ("Resolved", "Closed") and st.button(
            "Mark resolved", type="primary", icon=":material/task_alt:"):
        run(S.set_status, case_id, "Resolved", me["name"], now, ok="Case resolved.")

@st.fragment(run_every="5s")
def conversation(case_id):
    """Re-reads the thread every 5 seconds, so new customer messages show without a page refresh."""
    try:
        messages = S.case_detail(conn, case_id)[2]
    except S.ActionError:  # deleted by someone else meanwhile
        st.rerun(scope="app")
    with st.container(height=420, autoscroll=True):
        for m in messages:
            if m["sender"] == "customer":
                with st.chat_message("user", avatar=":material/person:"):
                    st.write(m["text"])
                    st.caption(m["created_at"])
            elif m["sender"] == "bot":
                with st.chat_message("assistant", avatar=":material/smart_toy:"):
                    st.write(m["text"])
            elif m["internal"]:
                with st.chat_message("note", avatar=":material/sticky_note_2:"):
                    st.warning(m["text"], title=f"Internal note by {m['staff_name']}")
                    st.caption(m["created_at"])
            else:
                with st.chat_message("staff", avatar=":material/support_agent:"):
                    st.success(m["text"])
                    st.caption(f"Reply by {m['staff_name']} · {m['created_at']}")


# Customer across the full width at the top; conversation and booking sit side by side below it
with ui.card("customer"):
    ui.card_title(":material/person: Customer")
    who, handoff, trip = st.columns(3, gap="medium")
    with who:
        st.write(contact["customer_name"] or "Name not given")
        if contact["mobile"]:
            st.markdown(f":material/call: [{contact['mobile']}](tel:{contact['mobile']})")
        if contact["email"]:
            st.markdown(f":material/mail: {contact['email']}")
        st.caption(f"Consent given: {contact['consent_at']}")
        with st.popover("Delete customer data", icon=":material/delete:", width="stretch"):
            st.warning("Deletes this case for good: name, mobile, email, chat, payments and history. "
                       "This cannot be undone.", icon=":material/warning:")
            typed = st.text_input(f"Type {ref} to confirm", key=f"delete-{ref}")
            if st.button("Delete for good", type="primary", icon=":material/delete_forever:"):
                if typed.strip().upper() == ref:
                    st.query_params.pop("case", None)  # the case will be gone, so go back to the inbox
                run(S.delete_customer_data, case_id, typed, me["name"], now)
    with handoff:
        with st.expander("Handoff and bot summary", icon=":material/info:", expanded=True):
            st.write(case["handoff_reason"])
            st.caption(f"Created: {case['created_at']}")
            if case["duplicate_flag"]:
                st.caption("This mobile has another open case.")
            if case["summary"]:
                st.info(case["summary"], title="Bot summary", icon=":material/smart_toy:")
    if case["type"] == "Booking":
        with trip:
            with st.expander("Trip details", icon=":material/directions_car:", expanded=True):
                for label, key in (("Destination", "destination"), ("Travel date", "travel_date"),
                                   ("Service", "service_type"), ("Pickup", "pickup_location"),
                                   ("Pickup time", "pickup_time"), ("Return date", "return_date"),
                                   ("Passengers", "passengers"), ("Vehicle", "preferred_vehicle"),
                                   ("Agreed km", "agreed_km")):
                    if case[key]:
                        st.markdown(f"{label}: **{case[key]}**")

centre, right = st.columns([3, 1.3], gap="medium")

with centre:
    with ui.card("conversation"):
        ui.card_title(":material/forum: Conversation")
        conversation(case_id)

    with ui.card("reply"):
        reply_tab, note_tab = st.tabs([":material/send: Reply to customer", ":material/sticky_note_2: Internal note"])
        with reply_tab:
            canned = {r["title"]: r["text"] for r in reports.canned_replies(conn)}
            # Picking a canned reply only fills the box. Staff can edit it; nothing goes out until Send.
            st.selectbox("Canned reply", list(canned), index=None, placeholder="Insert a canned reply",
                         key="canned_pick", on_change=lambda: ss.update(reply_text=canned.get(ss.canned_pick, "")))
            with st.form("reply", clear_on_submit=True, border=False):
                reply = st.text_area("Reply (ticket page, and email if the customer gave one)",
                                     max_chars=2000, key="reply_text")
                if st.form_submit_button("Send", type="primary", icon=":material/send:"):
                    run(S.send_reply, case_id, reply, me["staff_id"], me["name"], now, ok="Reply sent.")
        with note_tab:
            with st.form("note", clear_on_submit=True, border=False):
                note = st.text_area("Internal note (staff only, never shown to the customer)")
                if st.form_submit_button("Add note", icon=":material/add_comment:"):
                    run(S.add_note, case_id, note, me["staff_id"], me["name"], now, ok="Note added.")
        with st.expander("Add a canned reply", icon=":material/library_add:"):
            with st.form("canned", clear_on_submit=True, border=False):
                c_title = st.text_input("Title")
                c_text = st.text_area("Text")
                if st.form_submit_button("Save canned reply"):
                    run(reports.add_canned_reply, c_title, c_text, ok="Canned reply saved.")

with right:
    if case["type"] == "Booking":
        with ui.card("booking"):
            ui.card_title(":material/payments: Booking and payments")
            stage_idx = S.BOOKING_STAGES.index(case["booking_stage"]) if case["booking_stage"] else None
            with st.container(horizontal=True, vertical_alignment="bottom"):
                stage = st.selectbox("Booking stage", S.BOOKING_STAGES, index=stage_idx, placeholder="Not set")
                if st.button("Save", key="save_stage") and stage:
                    run(S.set_booking_stage, case_id, stage, me["name"], now)
            with st.container(horizontal=True, vertical_alignment="bottom"):
                quote = st.number_input("Quote amount (Rs)", min_value=0, step=100, value=case["quote_amount"] or 0)
                if st.button("Save", key="save_quote"):
                    run(S.set_quote, case_id, int(quote), me["name"], now, ok="Quote saved. Payment schedule created.")
            for p in payments:
                with st.container(horizontal=True, vertical_alignment="center"):
                    st.write(f"{p['stage'].title()}: **{format_rupees(p['amount'])}**")
                    st.badge(p["status"] + (f" {p['paid_on'][:10]}" if p["paid_on"] else ""),
                             color=PAYMENT_BADGE[p["status"]])
                    if p["status"] == "Due" and st.button("Mark paid", key=f"pay_{p['stage']}"):
                        run(S.record_payment, case_id, p["stage"], me["name"], now)
                    if p["status"] == "Refund due" and st.button("Refunded", key="refund"):
                        run(S.mark_refunded, case_id, me["name"], now)

    with ui.card("notes"), st.expander("Case notes", icon=":material/edit_note:", expanded=True):
        notes = st.text_area("Case notes", value=case["notes"] or "", label_visibility="collapsed")
        if st.button("Save notes", icon=":material/save:"):
            run(S.save_booking_details, case_id, notes, me["name"], now)

    with ui.card("history"), st.expander("Activity history", icon=":material/history:", expanded=True):
        with st.container(height=220):
            for entry in log:
                change = f"{entry['old_value']} → {entry['new_value']}" if entry["old_value"] else entry["new_value"]
                st.caption(f"{entry['at']} · {entry['by_user']} · {entry['action']}: {change}")
