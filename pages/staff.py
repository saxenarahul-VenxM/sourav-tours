"""Staff dashboard: KPIs, inbox and case view. Each staff member logs in with their own passcode. Open at /staff.
Looks like the website: white cards on a blue sky (see staff_ui.py)."""

import pandas as pd
import streamlit as st
import streamlit.components.v1 as components

import staff_ui as ui
from common import passcode_ok, start
from core import reports, routing
from core import staff as S
from core.cases import now_ist
from core.fare import format_rupees

st.set_page_config(page_title="Staff dashboard", page_icon=":material/support_agent:", layout="wide",
                   initial_sidebar_state="collapsed")
conn = start()
ss = st.session_state
ui.apply_style()

# Badge colours always come with a text label, so meaning never depends on colour alone.
STATUS_BADGE = {"New": "blue", "Assigned": "violet", "In Progress": "orange",
                "Waiting for Customer": "yellow", "Resolved": "green", "Closed": "gray"}
PRIORITY_BADGE = {"High": "red", "Medium": "orange", "Low": "gray"}
PAYMENT_BADGE = {"Due": "gray", "Paid": "green", "Refund due": "orange", "Refunded": "blue"}
WEBSITE = "https://saxenarahul-venxm.github.io/sourav-tours-site/"  # the live website (GitHub Pages)

# ---------- Passcode ----------
if not ss.get("staff_name"):
    # Website hero look: the website's turning globe fills the page behind the login card
    st.html("<style>.st-key-login-globe iframe { position: fixed; inset: 0; width: 100vw !important; height: 100vh !important; z-index: 0; }"
            ".st-key-card-login { position: relative; z-index: 1; } .stAppHeader { z-index: 2; }</style>")
    with st.container(key="login-globe"):
        components.html(ui.globe_page(), height=1)
    _, mid = st.columns([1.7, 1], gap="large", vertical_alignment="center")
    with mid:
        st.space("large")
        with ui.card("login"):
            st.badge("Staff only", icon=":material/lock:", color="primary")
            st.title("Staff dashboard")
            st.caption("Sourav Tours & Travels · pick your name and enter your own passcode.")
            with st.form("login", border=False):
                name = st.selectbox("Your name", [s["name"] for s in S.staff_list(conn)])
                code = st.text_input("Passcode", type="password")
                if st.form_submit_button("Open dashboard", type="primary", icon=":material/lock_open:",
                                         width="stretch"):
                    if passcode_ok(name, code):
                        ss.staff_name = name
                        st.rerun()
                    st.error("Wrong passcode for this name, or no passcode has been set for you.")
            st.link_button("Back to website", WEBSITE, icon=":material/arrow_back:", type="tertiary")
    st.stop()

# ---------- Top bar ----------
team = S.staff_list(conn)
me = next(s for s in team if s["name"] == ss.staff_name)  # who logged in; replies and logs use this name
tools = ui.nav_bar("Staff dashboard")
with tools:
    # switch_page keeps the session (and the passcode login); a plain link would reload and lock it.
    if st.button("Summary", icon=":material/monitoring:"):
        st.switch_page("pages/summary.py")
    if st.button("Customer chat", icon=":material/chat:"):
        st.switch_page("app.py")
    if st.button("Lock", icon=":material/lock:", type="primary"):
        del ss.staff_name
        st.rerun()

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


def open_selected_row():
    """Clicking a row in the inbox opens that case below."""
    rows = ss.inbox_df.selection.rows
    if rows:
        st.query_params["case"] = ss.inbox_refs[rows[0]]
        ss.jump = True


# ---------- Hero, KPIs and inbox (refresh every 30 seconds) ----------
with st.container(horizontal=True, vertical_alignment="bottom", horizontal_alignment="distribute"):
    ui.hero("Staff dashboard", "Inbox and cases", f"Signed in as {me['name']}")
    with ui.card("views", width="content"):  # white pill bar, so the selected view stays visible
        view = st.segmented_control("View", S.VIEWS, default="All open", key="view", required=True,
                                    label_visibility="collapsed")


def bar_chart(df, color, alt, horizontal=False):
    """One small single-series bar chart with a hover tooltip, in the website's colours."""
    cat, val = {"type": "category", "inverse": horizontal}, {"type": "value", "minInterval": 1}
    st.echarts_chart({
        "tooltip": {"trigger": "axis"},
        "grid": {"left": 8, "right": 16, "top": 12, "bottom": 8, "containLabel": True},
        "dataset": {"source": df},
        "xAxis": val if horizontal else cat, "yAxis": cat if horizontal else val,
        "series": [{"type": "bar", "itemStyle": {"color": color, "borderRadius": [0, 4, 4, 0] if horizontal else [4, 4, 0, 0]},
                    "barMaxWidth": 28, "encode": {"x": 1, "y": 0} if horizontal else {"x": 0, "y": 1}}],
    }, height=220, alt=alt)


def kpi_charts(open_rows, now):
    """Charts under the KPIs: new cases per day, and what the open cases are (status, type)."""
    days = pd.DataFrame(reports.new_cases_by_day(conn, now.date()), columns=["Day", "New cases"])
    days["Day"] = pd.to_datetime(days["Day"]).dt.strftime("%d %b")
    status = pd.DataFrame([(s, sum(r["status"] == s for r in open_rows))
                           for s in ("New", "Assigned", "In Progress", "Waiting for Customer")],
                          columns=["Status", "Open cases"])
    types = pd.Series([r["type"] for r in open_rows], dtype=str).value_counts()
    types = types.rename_axis("Type").reset_index(name="Open cases")
    trend, by_status, by_type = st.columns([2, 1.2, 1.2], gap="medium")
    with trend, ui.card("chart-days", height="stretch"):
        ui.card_title(":material/bar_chart: New cases, last 14 days")
        bar_chart(days, "#1D4ED8", f"New cases per day, {days['New cases'].sum()} in the last 14 days")
    with by_status, ui.card("chart-status", height="stretch"):
        ui.card_title(":material/radio_button_checked: Open cases by status")
        bar_chart(status, "#1D4ED8", "Open cases by status", horizontal=True)
    with by_type, ui.card("chart-type", height="stretch"):
        ui.card_title(":material/category: Open cases by type")
        if types.empty:
            st.caption("No open cases.")
        else:
            bar_chart(types, "#C2410C", "Open cases by type", horizontal=True)


@st.fragment(run_every="30s")
def inbox_table():
    if ss.pop("jump", False):
        st.rerun(scope="app")
    now = now_ist()
    routing.route_new_cases(conn, now)  # after-hours queue goes out from 9 AM
    reminders = routing.reminders(conn, now)
    open_rows = S.inbox(conn, "All open")
    kpis = (("New", S.count_new(conn), ":material/fiber_new:"),
            ("Open", len(open_rows), ":material/inbox:"),
            ("High priority", sum(r["priority"] == "High" for r in open_rows), ":material/priority_high:"),
            ("Waiting on customer", sum(r["status"] == "Waiting for Customer" for r in open_rows),
             ":material/hourglass_top:"),
            ("Reminders", len(reminders), ":material/alarm:"))
    with ui.card("kpis"):
        for col, (label, value, icon) in zip(st.columns(len(kpis)), kpis):
            col.metric(label, value, icon=icon)
    kpi_charts(open_rows, now)
    if reminders:
        with ui.card("reminders"), st.expander(f"{len(reminders)} case(s) need attention", icon=":material/alarm:"):
            st.markdown("\n".join(f"- **{ref}**: {text}" for ref, text in reminders))

    with ui.card("inbox"):
        ui.card_title(f":material/inbox: {view}")
        rows = S.inbox(conn, view, me["staff_id"])
        if not rows:
            st.info("No cases in this view.", icon=":material/inbox:")
            return
        ss.inbox_refs = [r["reference"] for r in rows]
        df = pd.DataFrame([{
            "Reference": r["reference"], "Priority": r["priority"], "Status": r["status"], "Type": r["type"],
            "Stage": r["booking_stage"] or "", "Customer": r["customer_name"] or "", "Channel": r["channel"],
            "Waiting": S.waiting_text(r["created_at"], now), "Assigned": r["assigned_to"] or "Not assigned",
            "Flags": [x for x, on in (("After hours", r["after_hours"]), ("Duplicate", r["duplicate_flag"]),
                                      ("System", r["system_flag"])) if on],
        } for r in rows])
        st.dataframe(df, hide_index=True, key="inbox_df", on_select=open_selected_row,
                     selection_mode="single-row",
                     column_config={"Reference": st.column_config.TextColumn(pinned=True),
                                    "Flags": st.column_config.ListColumn("Flags")},
                     alt="Cases in the selected view. Select a row to open the case.")
        st.caption(f"Select a row to open the case · updated {now:%H:%M:%S}, refreshes every 30 seconds")


inbox_table()

# ---------- Case view ----------
refs = [r["reference"] for r in S.inbox(conn, view, me["staff_id"])]
wanted = st.query_params.get("case")
if wanted and wanted not in refs:
    refs.insert(0, wanted)
if not refs:
    st.stop()

st.space("medium")
ui.section_title("Case details", "Open", "case")
head = ui.card("case-head")
with head:
    with st.container(horizontal=True, vertical_alignment="center"):
        ref = st.selectbox("Open case", refs, index=refs.index(wanted) if wanted in refs else 0,
                           width=200, label_visibility="collapsed")
        badges = st.container(horizontal=True, vertical_alignment="center")
    actions = st.container(horizontal=True, vertical_alignment="bottom")
row = conn.execute("SELECT case_id FROM cases WHERE reference = ?", (ref,)).fetchone()
if row is None:
    st.warning("Case not found.")
    st.stop()
case_id = row["case_id"]
st.query_params["case"] = ref
case, contact, messages, payments, log = S.case_detail(conn, case_id)
now = now_ist()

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


left, centre, right = st.columns([1, 2, 1.3], gap="medium")

with left:
    with ui.card("customer"):
        ui.card_title(":material/person: Customer")
        st.write(contact["customer_name"] or "Name not given")
        if contact["mobile"]:
            st.markdown(f":material/call: [{contact['mobile']}](tel:{contact['mobile']})")
        if contact["email"]:
            st.markdown(f":material/mail: {contact['email']}")
        st.caption(f"Consent given: {contact['consent_at']}")
        with st.expander("Handoff and bot summary", icon=":material/info:"):
            st.write(case["handoff_reason"])
            st.caption(f"Created: {case['created_at']}")
            if case["duplicate_flag"]:
                st.caption("This mobile has another open case.")
            if case["summary"]:
                st.info(case["summary"], title="Bot summary", icon=":material/smart_toy:")
        if case["type"] == "Booking":
            with st.expander("Trip details", icon=":material/directions_car:", expanded=True):
                for label, key in (("Destination", "destination"), ("Travel date", "travel_date"),
                                   ("Service", "service_type"), ("Pickup", "pickup_location"),
                                   ("Pickup time", "pickup_time"), ("Return date", "return_date"),
                                   ("Passengers", "passengers"), ("Vehicle", "preferred_vehicle"),
                                   ("Agreed km", "agreed_km")):
                    if case[key]:
                        st.markdown(f"{label}: **{case[key]}**")
        with st.popover("Delete customer data", icon=":material/delete:", width="stretch"):
            st.warning("Deletes this case for good: name, mobile, email, chat, payments and history. "
                       "This cannot be undone.", icon=":material/warning:")
            typed = st.text_input(f"Type {ref} to confirm", key=f"delete-{ref}")
            if st.button("Delete for good", type="primary", icon=":material/delete_forever:"):
                if typed.strip().upper() == ref:
                    st.query_params.pop("case", None)  # the case will be gone, so open the next one
                run(S.delete_customer_data, case_id, typed, me["name"], now)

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

    with ui.card("notes"), st.expander("Case notes", icon=":material/edit_note:", expanded=bool(case["notes"])):
        notes = st.text_area("Case notes", value=case["notes"] or "", label_visibility="collapsed")
        if st.button("Save notes", icon=":material/save:"):
            run(S.save_booking_details, case_id, notes, me["name"], now)

    with ui.card("history"), st.expander("Activity history", icon=":material/history:"):
        with st.container(height=220):
            for entry in log:
                change = f"{entry['old_value']} → {entry['new_value']}" if entry["old_value"] else entry["new_value"]
                st.caption(f"{entry['at']} · {entry['by_user']} · {entry['action']}: {change}")
