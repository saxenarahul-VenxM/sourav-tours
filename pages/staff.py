"""Staff dashboard: KPIs and inbox; a row opens that case on its own page (pages/case.py). Each staff member logs in with their own passcode. Open at /staff.
Looks like the website: white cards on a blue sky (see staff_ui.py)."""

import pandas as pd
import streamlit as st
import streamlit.components.v1 as components

import staff_ui as ui
from common import passcode_ok, start
from core import reports, routing
from core import staff as S
from core.cases import now_ist

st.set_page_config(page_title="Staff dashboard", page_icon=":material/support_agent:", layout="wide",
                   initial_sidebar_state="collapsed")
conn = start()
ss = st.session_state
ui.apply_style()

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
        with st.container(horizontal=True, vertical_alignment="center", horizontal_alignment="distribute"):
            ui.card_title(f":material/inbox: {view}")
            picking = st.toggle("Select cases", key="select_mode",
                                help="Tick cases to download them as a CSV file")
        rows = S.inbox(conn, view, me["staff_id"])
        if not rows:
            st.info("No cases in this view.", icon=":material/inbox:")
            return
        df = pd.DataFrame([{
            "Reference": r["reference"], "Priority": r["priority"], "Status": r["status"], "Type": r["type"],
            "Stage": r["booking_stage"] or "", "Customer": r["customer_name"] or "", "Channel": r["channel"],
            "Waiting": S.waiting_text(r["created_at"], now), "Assigned": r["assigned_to"] or "Not assigned",
            "Flags": [x for x, on in (("After hours", r["after_hours"]), ("Duplicate", r["duplicate_flag"]),
                                      ("System", r["system_flag"])) if on],
        } for r in rows])
        # Normal: a click on any cell opens that case. Select mode: tick boxes to download, nothing opens.
        mode = "multi-row" if picking else "single-cell"
        picked = st.dataframe(df, hide_index=True, key=f"inbox_df_{mode}", on_select="rerun",
                              selection_mode=mode,
                              column_config={"Reference": st.column_config.TextColumn(pinned=True),
                                             "Flags": st.column_config.ListColumn("Flags")},
                              alt="Cases in the selected view. Click a case to open it.")
        if not picking:
            if picked.selection.cells:  # the case opens on its own page; Back to inbox returns here
                st.switch_page("pages/case.py", query_params={"case": rows[picked.selection.cells[0][0]]["reference"]})
            st.caption(f"Click a case to open it · updated {now:%H:%M:%S}, refreshes every 30 seconds")
            return
        if not picked.selection.rows:
            st.caption("Tick the cases to download.")
            return
        chosen = df.iloc[picked.selection.rows].assign(Flags=lambda d: d["Flags"].str.join(", "))
        st.download_button(f"Download {len(chosen)} selected (CSV)", chosen.to_csv(index=False),
                           file_name=f"cases-{now:%Y-%m-%d}.csv", mime="text/csv",
                           icon=":material/download:", type="primary", on_click="ignore")


inbox_table()

