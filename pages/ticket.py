"""Customer ticket page (/ticket): enter reference + mobile (or email), read staff replies, write back.
Internal notes are never shown: the thread comes from public_thread(), which skips them."""

import streamlit as st

from common import start
from core import staff as S
from core import ticket
from core.cases import now_ist, reply_time_text

st.set_page_config(page_title="Check your ticket", page_icon="🎫")
conn = start()
ss = st.session_state
ss.setdefault("ticket_tries", [])
ss.setdefault("ticket_sent", [])

if st.button("Back to chat", icon=":material/arrow_back:", type="tertiary"):
    st.switch_page("app.py")  # keeps the session, so the chat is still there
st.title("Check your ticket")
st.caption("Sourav Tours & Travels · Phone/WhatsApp +91 9958155377 / +91 9958777249")

if "ticket_case" not in ss:
    with st.form("find"):
        ref = st.text_input("Reference number", placeholder="STS-0001")
        who = st.text_input("Mobile number (or the email you gave us)")
        if st.form_submit_button("Open ticket"):
            row, error = ticket.find_case(conn, ref, who, ss.ticket_tries, now_ist())
            if row:
                ss.ticket_case = row["case_id"]
                st.rerun()
            st.error(error)
    st.stop()

case_id = ss.ticket_case
case = conn.execute("SELECT reference, status FROM cases WHERE case_id = ?", (case_id,)).fetchone()
if case is None:  # deleted by the 60-day clean-up
    ss.pop("ticket_case")
    st.rerun()

st.subheader(f"Ticket {case['reference']}")


@st.fragment(run_every="5s")
def thread():
    """Re-reads status and thread every 5 seconds, so staff replies show without a refresh."""
    status = conn.execute("SELECT status FROM cases WHERE case_id = ?", (case_id,)).fetchone()
    if status is None:
        st.rerun(scope="app")
    st.write(f"Status: **{status['status']}**")
    for m in S.public_thread(conn, case_id):
        with st.chat_message("user" if m["sender"] == "customer" else "assistant",
                             avatar=None if m["sender"] == "customer" else "🧑‍💼"):
            st.write(m["text"])
            st.caption(m["created_at"])


thread()

if case["status"] == "Closed":
    st.info("This case is closed. For a new trip or question, please start a new chat.")
else:
    with st.form("reply", clear_on_submit=True):
        text = st.text_area("Your reply", max_chars=500)
        if st.form_submit_button("Send reply"):
            error = ticket.customer_reply(conn, case_id, text, ss.ticket_sent, now_ist())
            if error:
                st.error(error)
            else:
                ss.ticket_flash = f"Your reply is added. {reply_time_text(now_ist())}"
                st.rerun()  # so the thread above shows the new reply
if flash := ss.pop("ticket_flash", None):
    st.success(flash)

if st.button("Close ticket view"):
    ss.pop("ticket_case")
    st.rerun()
