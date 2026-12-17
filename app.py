"""Customer chat page. Run:  streamlit run app.py"""

from datetime import date

import streamlit as st

from common import start
from core import bot, cases, chat_fare, rules

st.set_page_config(page_title="Sourav Tours & Travels", page_icon="🚐")
conn = start()

if "chat" not in st.session_state:
    st.session_state.chat = bot.new_state()
    st.session_state.history = [{"role": "assistant", "text": bot.WELCOME, "id": None}]
    st.session_state.rated = set()
state = st.session_state.chat
history = st.session_state.history


def add_replies(replies):
    for r in replies:
        history.append({"role": "assistant", "text": r["text"], "id": r["id"]})


# Opened from the website's chat panel (website/chat.js adds widget=1): the panel already shows
# the name and contacts, and customers on the website should not see the staff login.
# Kept in the session, so coming back from the ticket page still hides the title and staff login.
widget = st.session_state.widget = st.query_params.get("widget") == "1" or st.session_state.get("widget", False)
vehicles = [r["name"] for r in conn.execute("SELECT name FROM vehicles WHERE active = 1")]
BIGGER_VEHICLE = "Booking enquiry: bigger vehicle needed (group too big for one vehicle)"

# Website links open a form once: the enquiry bar (book=1) pre-fills the booking form with what the
# customer typed; "Raise a complaint" (complaint=1) opens the complaint form.
link = st.query_params.get("book") == "1" or st.query_params.get("complaint") == "1"
if widget and link and not st.session_state.get("link_used"):
    st.session_state.link_used = True
    if st.query_params.get("complaint") == "1":
        bot.open_complaint_form(state)  # does nothing once this chat already has a reference
    elif not state["reference"]:
        bot.open_booking_form(state)
        state["prefill"].update(bot.prefill_from_link(st.query_params, vehicles, date.today()))
        if st.query_params.get("need") == "bigger":  # quote: group too big for one vehicle; staff see this reason
            state["handoff"]["reason"] = BIGGER_VEHICLE

# ---------- Header and sidebar (not in the website panel: it is narrow and has its own header) ----------
if widget:
    # The panel is narrow: a smaller root size shrinks all text, inputs and spacing together (Streamlit uses rem)
    st.html("<style>html { font-size: 14px; } .stForm h3 { font-size: 1.25rem; }</style>")
else:
    st.title("Sourav Tours & Travels")
    st.caption("Chauffeur-driven vehicles from Delhi · Phone/WhatsApp +91 9958155377 / +91 9958777249 · "
               "souravtours@hotmail.com")
    with st.sidebar:
        if st.button("Start a new chat", icon=":material/add_comment:"):
            for k in ("chat", "history", "rated", "seen_staff"):
                st.session_state.pop(k, None)
            st.rerun()
        st.divider()
        # Only opens the passcode screen; no staff data is shown without the passcode.
        if st.button("Staff login", icon=":material/lock:", type="tertiary"):
            st.switch_page("pages/staff.py")

# ---------- Chat history ----------
for i, item in enumerate(history):
    with st.chat_message(item["role"], avatar=":material/support_agent:" if item["role"] == "staff" else None):
        st.markdown(item["text"])
        if item["role"] == "assistant" and item["id"]:
            rating = st.feedback("thumbs", key=f"fb_{item['id']}")
            if rating is not None and item["id"] not in st.session_state.rated:
                cases.save_feedback(conn, item["id"], "up" if rating == 1 else "down", cases.now_ist())
                st.session_state.rated.add(item["id"])


@st.fragment(run_every="5s")
def watch_staff_replies():
    """Once a case exists, staff replies show up in this chat by themselves (checked every 5 seconds)."""
    seen = st.session_state.setdefault("seen_staff", set())  # staff reply message_ids already shown
    new = [m for m in cases.staff_replies(conn, state["conversation_id"]) if m["message_id"] not in seen]
    for m in new:
        seen.add(m["message_id"])
        history.append({"role": "staff", "text": f"**Sourav Tours team:** {m['text']}", "id": None})
    if new:
        st.rerun(scope="app")  # redraw the whole chat so the reply sits in order


if state["reference"]:
    watch_staff_replies()

# ---------- Forms (shown after a handoff) ----------
def consent_box():
    return st.checkbox(bot.CONSENT_LINE)


def show_errors(errors):
    for e in errors:
        st.error(e)


if state["form"] == "booking":
    p = state["prefill"]
    # Only use pre-fill values of the right type (AI fields may be plain text).
    pre_date = p.get("travel_date") if isinstance(p.get("travel_date"), date) else None
    pre_pax = p.get("passengers") if isinstance(p.get("passengers"), int) else 0
    pre_vehicle = vehicles.index(p["preferred_vehicle"]) if p.get("preferred_vehicle") in vehicles else None
    with st.form("booking_form"):
        st.subheader("Trip details")
        if state["handoff"] and state["handoff"]["reason"] == BIGGER_VEHICLE:
            st.info("You asked for one bigger vehicle (such as a bus) for your group. "
                    "Our team checks what is available and gets back to you.", icon=":material/airport_shuttle:")
        name =st.text_input("Your name *", value=p.get("customer_name", ""))
        mobile = st.text_input("Mobile number *", value=p.get("mobile", ""), placeholder="+91 98XXXXXXXX")
        email = st.text_input("Email (optional)")
        destination = st.text_input("Destination or route *", value=p.get("destination", ""))
        travel_date = st.date_input("Travel date *", value=pre_date, min_value=date.today())
        service_type = st.selectbox("Service required *", cases.SERVICE_TYPES, index=None,
                                    placeholder="Choose a service")
        with st.expander("More details (optional)", expanded=bool(pre_pax or pre_vehicle is not None)):
            pickup_location = st.text_input("Pickup location in Delhi", value=p.get("pickup_location", ""))
            pickup_time = st.time_input("Pickup time", value=None)
            return_date = st.date_input("Return date", value=None, min_value=date.today())
            passengers = st.number_input("Passengers", min_value=0, max_value=50, step=1, value=pre_pax)
            preferred_vehicle = st.selectbox("Preferred vehicle", vehicles, index=pre_vehicle,
                                             placeholder="No preference")
            # Round trip = pickup -> destination, the tour there, and back on the return day: all km together
            trip_km = chat_fare.round_trip_hint(p.get("destination", ""))
            agreed_km = st.number_input(
                "Total km for the whole trip (if known)", min_value=0, step=10,
                help="Round trip: from pickup to your destination, your tour there, and back on your return day, "
                     "all together." + (f" {trip_km}" if trip_km else "") + " Leave 0 if you don't know; our team works it out.")
        with st.expander("Add extra information (optional)", icon=":material/edit_note:"):
            details = st.text_area("Anything else we should know?", max_chars=rules.MAX_CHARS,
                                   placeholder="Luggage, child seats, stops on the way, a senior citizen travelling...")
        consent = consent_box()
        if st.form_submit_button("Send enquiry", type="primary"):
            errors, replies = bot.submit_form(conn, state, {
                "name": name, "mobile": mobile, "email": email, "destination": destination,
                "travel_date": travel_date, "service_type": service_type,
                "pickup_location": pickup_location,
                "pickup_time": pickup_time.strftime("%H:%M") if pickup_time else None,
                "return_date": return_date, "passengers": int(passengers) or None,
                "preferred_vehicle": preferred_vehicle, "agreed_km": int(agreed_km) or None,
                "consent": consent, "details": details,
            })
            show_errors(errors)
            if replies:
                add_replies(replies)
                st.rerun()

elif state["form"] == "contact":
    with st.form("contact_form"):
        complaint = state["handoff"].get("details")  # "Raise a complaint" button: ask what went wrong
        st.subheader("Raise a complaint" if complaint else "Your contact details")
        details = st.text_area("What went wrong? *", max_chars=rules.MAX_CHARS,
                               placeholder="Your booking reference (if you have one), the trip date and what happened"
                               ) if complaint else ""
        name = st.text_input("Your name (optional)")
        mobile = st.text_input("Mobile number", value=state["prefill"].get("mobile", ""),
                               placeholder="+91 98XXXXXXXX")
        email = st.text_input("Email")
        st.caption("Please give at least one: mobile or email.")
        consent = consent_box()
        if st.form_submit_button("Send to our team", type="primary"):
            errors, replies = bot.submit_form(conn, state, {
                "name": name, "mobile": mobile, "email": email, "consent": consent, "details": details})
            show_errors(errors)
            if replies:
                add_replies(replies)
                st.rerun()

elif not state["reference"]:
    # Short labels and compact buttons, so all three fit on one line in the narrow website chat panel
    st.html("<style>.st-key-chat_actions { gap: 0.5rem; }"
            ".st-key-chat_actions button { min-height: 2.25rem; padding: 0.25rem 0.875rem; }"
            ".st-key-chat_actions button p { font-size: 0.875rem; }</style>")
    with st.container(horizontal=True, key="chat_actions"):
        if st.button("Book a trip", type="primary"):
            bot.open_booking_form(state)
            st.rerun()
        # Earlier enquiries open on the ticket page (reference number + mobile), so nobody can read
        # another customer's queries by typing only their mobile number.
        if st.button("My queries", icon=":material/history:", help="Open my previous queries"):
            st.switch_page("pages/ticket.py")  # keeps the session, so "Back to chat" returns to this chat
        if st.button("Complaint", icon=":material/report:", help="Raise a complaint"):
            bot.open_complaint_form(state)
            st.rerun()

if state["reference"]:
    st.info(f"Your reference number is **{state['reference']}**. Please note it down to check our "
            f"team's reply.")
    st.page_link("pages/ticket.py", label="Check replies on the ticket page", icon="🎫")

# ---------- Message box ----------
if prompt := st.chat_input("Type your message", max_chars=500):
    history.append({"role": "user", "text": prompt, "id": None})
    add_replies(bot.handle_message(conn, state, prompt))
    st.rerun()
