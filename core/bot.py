"""Chat brain. Order for every message:
  length and rate checks -> open case? -> rules (handoff triggers) -> fare -> group size -> FAQ
  -> AI (intent, then an answer from the business facts) -> not understood.
No Streamlit here, so everything can be tested with pytest.
"""

from datetime import date

from core import ai, cases, faq, routing, rules, staff
from core.chat_fare import DISTANCES, fare_reply, seats_reply

HELP_HINT = "You can ask me about our vehicles, fares, booking, payment or cancellation."
# The opening and the reply to "hi" never ask for personal details. Contact and trip details are
# asked only at a handoff (booking, complaint, "call me", or a question the bot cannot answer).
WELCOME = f"Welcome to Sourav Tours & Travels! How can I help you today? {HELP_HINT}"
GREETING_REPLY = f"Hello! How can I help you today? {HELP_HINT}"
CONSENT_LINE = "I agree that Sourav Tours & Travels may contact me by mobile or email about this enquiry."

HANDOFF_INTRO = {
    "Complaint or refund dispute": "I'm sorry about this. I'll pass your complaint to our team.",
    "Negative sentiment": "I'm sorry for the trouble. I'll pass your message to our team.",
    "Customer asked for a person": "Sure, I'll ask our team to get in touch with you.",
    "Availability question": "I can't confirm vehicle availability in chat. Our team will check and reply.",
    "Custom tour or unusual trip": None,  # uses the "fixed tour packages" FAQ answer instead
    "Urgent trip (within 24 hours)": "This is an urgent trip, so our team will handle it directly.",
    "Booking enquiry": "Happy to help with your booking.",
    "Not understood twice": "Sorry, I could not understand. I'll pass your message to our team.",
    "System error": "Sorry, something went wrong on our side. I'll pass your message to our team.",
}

BOOKING_TRIGGER = {"case_type": "Booking", "reason": "Booking enquiry", "high": False}


def new_state():
    """Per-session chat state (kept in st.session_state by the app)."""
    return {
        "conversation_id": None,
        "sent_at": [],        # times of customer messages, for the rate limit
        "unknown_count": 0,   # consecutive messages the bot did not understand
        "form": None,         # None, "booking" or "contact": which form the page shows
        "handoff": None,      # {"case_type", "reason", "high", "system_flag"} waiting for the form
        "prefill": {},        # fields the AI picked out, to pre-fill the booking form
        "reference": None,    # STS-0001 once a case exists
    }


def _reply(conn, state, text, now):
    msg_id = cases.add_message(conn, state["conversation_id"], "bot", text, now)
    return {"id": msg_id, "text": text}


def _start_handoff(conn, state, trigger, system_flag=False):
    """Remember the trigger and decide which form to show. Returns the bot's intro text."""
    state["handoff"] = {**trigger, "system_flag": system_flag}
    state["unknown_count"] = 0
    if trigger["case_type"] == "Booking":
        state["form"] = "booking"
        ask = "Please fill in your trip details in the form below so our team can contact you."
    else:
        state["form"] = "contact"
        ask = "Please share your mobile number or email in the form below."
    intro = HANDOFF_INTRO.get(trigger["reason"])
    if trigger["reason"] == "Custom tour or unusual trip":
        intro = faq.answer_for(conn, "Do you offer fixed tour packages?")
    return f"{intro} {ask}" if intro else ask


def open_booking_form(state):
    """'Book a trip' button on the page."""
    if not state["reference"]:
        state["handoff"] = {"case_type": "Booking", "reason": "Booking enquiry", "high": False,
                            "system_flag": False}
        state["form"] = "booking"


def open_complaint_form(state):
    """'Raise a complaint' button (chat panel or website): High priority, and the customer writes what went
    wrong in the form, since there is no chat message to read it from."""
    if not state["reference"]:
        state["handoff"] = {"case_type": "Complaint", "reason": "Complaint or refund dispute", "high": True,
                            "system_flag": False, "details": True}
        state["form"] = "contact"


def prefill_from_link(params, vehicles, today):
    """Website enquiry bar -> booking form pre-fill. The values come from the URL, so each one is
    checked and anything invalid is dropped. The customer still reviews and submits the form."""
    out = {}
    dest = (params.get("dest") or "").strip()[:100]
    if dest:
        out["destination"] = dest
    pickup = (params.get("from") or "").strip()[:100]
    if pickup:
        out["pickup_location"] = pickup
    try:
        travel = date.fromisoformat(params.get("date") or "")
        if travel >= today:
            out["travel_date"] = travel
    except ValueError:
        pass
    pax = params.get("pax") or ""
    if pax.isdigit() and 1 <= int(pax) <= 50:
        out["passengers"] = int(pax)
    if params.get("vehicle") in vehicles:
        out["preferred_vehicle"] = params["vehicle"]
    return out


def _facts(conn):
    """Business facts the AI may answer from: vehicles, distances from Delhi and the FAQ answers."""
    lines = [f"- {v['name']}: {v['passengers']} passengers (driver not counted), Rs {v['standard_rate']}/km, "
             f"Rs {v['beyond_rate']}/km beyond the agreed km"
             for v in conn.execute("SELECT * FROM vehicles WHERE active = 1 ORDER BY vehicle_id")]
    lines.append("- Approximate one-way road km from Delhi: " + ", ".join(f"{p} {d['km']}" for p, d in DISTANCES.items() if p != "Delhi"))
    lines += [f"- Q: {f['question']} A: {f['answer']}"
              for f in conn.execute("SELECT question, answer FROM faqs WHERE active = 1 ORDER BY faq_id")]
    return "\n".join(lines)


def _decide(conn, state, text):
    """Return the bot's answer text for one customer message."""
    if rules.is_greeting(text):
        state["unknown_count"] = 0
        return GREETING_REPLY

    if rules.is_self_drive(text):
        state["unknown_count"] = 0
        return faq.answer_for(conn, "Are self-drive rentals available?")

    seats = seats_reply(conn, text)
    trigger = rules.check_handoff(text)
    if trigger:
        mobile = rules.mobile_in_text(text)
        if mobile:
            state["prefill"]["mobile"] = mobile
        handoff = _start_handoff(conn, state, trigger)
        # "12 log ke liye gaadi chahiye": answer which vehicles fit, then still show the booking form
        return f"{seats}\n\n{handoff}" if seats and trigger["case_type"] == "Booking" else handoff

    answer = fare_reply(conn, text)
    if answer:
        state["unknown_count"] = 0
        return answer

    if seats:
        state["unknown_count"] = 0
        # "Agra jaana hai, 5 log hain" (a place or date given) is also a booking: then the vehicles AND
        # the booking form. "12 log ke liye gaadi?" alone is just a question.
        try:
            result = ai.classify(text)
        except ai.AIError:
            return seats
        if result["intent"] != "booking" or not {"destination", "travel_date"} & result["fields"].keys():
            return seats
        state["prefill"].update(result["fields"])
        return f"{seats}\n\n{_start_handoff(conn, state, BOOKING_TRIGGER)}"

    rows = faq.match_parts(conn, text)
    if rows:
        state["unknown_count"] = 0
        return "\n\n".join(r["answer"] for r in rows)

    try:
        result = ai.classify(text)
    except ai.AIError:
        trigger = {"case_type": "Query", "reason": "System error", "high": False}
        return _start_handoff(conn, state, trigger, system_flag=True)

    if result["intent"] == "booking":
        state["prefill"].update(result["fields"])
        return _start_handoff(conn, state, BOOKING_TRIGGER)
    if result["intent"] == "fare":
        state["unknown_count"] = 0
        return "Please tell me the vehicle and your agreed round-trip kilometres, for example \"Ertiga 300 km\"."
    if result["intent"] == "greeting":
        state["unknown_count"] = 0
        return f"You're welcome! {HELP_HINT}"
    if result["intent"] in ("faq", "other"):
        answer = ai.answer(text, _facts(conn))
        if answer:
            state["unknown_count"] = 0
            return answer

    state["unknown_count"] += 1
    if state["unknown_count"] >= 2:
        return _start_handoff(conn, state, {"case_type": "Query", "reason": "Not understood twice", "high": False})
    return f"Sorry, I didn't understand that. {HELP_HINT}"


def handle_message(conn, state, text, now=None):
    """Process one customer message. Returns a list of bot replies: [{"id", "text"}].
    id is None for replies that are not saved (too long, rate limited)."""
    now = now or cases.now_ist()
    text = (text or "").strip()
    if not text:
        return []
    if rules.too_long(text):
        return [{"id": None, "text": f"Please keep your message under {rules.MAX_CHARS} characters."}]
    if rules.rate_limited(state["sent_at"], now):
        return [{"id": None, "text": "You have sent too many messages. Please wait a few minutes and try again."}]
    state["sent_at"] = [t for t in state["sent_at"] if now - t < rules.RATE_LIMIT_WINDOW] + [now]

    if state["conversation_id"] is None:
        state["conversation_id"] = cases.start_conversation(conn, now)
        cases.add_message(conn, state["conversation_id"], "bot", WELCOME, now)
    cases.add_message(conn, state["conversation_id"], "customer", text, now)

    # Case already with staff: the bot only shares the reference and reply time.
    if state["reference"]:
        case = conn.execute("SELECT case_id FROM cases WHERE reference = ?", (state["reference"],)).fetchone()
        if case:
            staff.customer_answered(conn, case["case_id"], text, now)
        return [_reply(conn, state, f"Your message is added to {state['reference']}. "
                                    f"{cases.reply_time_text(now)}", now)]

    return [_reply(conn, state, _decide(conn, state, text), now)]


def submit_form(conn, state, form, now=None):
    """Called when the customer submits the booking or contact form.
    Returns (errors, replies). A case is created only when there are no errors."""
    now = now or cases.now_ist()
    h = state["handoff"]
    if not h or state["reference"]:
        return ["There is no open request."], []

    if state["form"] == "booking":
        errors, contact, booking = cases.validate_booking(form, now.date())
    else:
        errors, contact = cases.validate_contact(form)
        booking = None
    details = (form.get("details") or "").strip()
    if h.get("details") and not details:  # the complaint form needs it; elsewhere it is optional extra information
        errors.append("Please tell us what went wrong.")
    elif rules.too_long(details):
        errors.append(f"Please keep it under {rules.MAX_CHARS} characters.")
    if errors:
        return errors, []

    if booking:
        priority = cases.priority_from_travel_date(date.fromisoformat(booking["travel_date"]), now.date())
    else:
        priority = "Low"  # Query without a trip date
    if h["high"]:
        priority = "High"

    if state["conversation_id"] is None:  # form opened from the button before any message
        state["conversation_id"] = cases.start_conversation(conn, now)
        cases.add_message(conn, state["conversation_id"], "bot", WELCOME, now)
    if details:  # complaint text or extra information, so staff and the summary see it like a chat message
        cases.add_message(conn, state["conversation_id"], "customer", details, now)

    summary = ai.summarise(cases.customer_texts(conn, state["conversation_id"]))
    ref = cases.create_case(conn, state["conversation_id"], h["case_type"], h["reason"], priority,
                            contact, now, booking=booking, summary=summary,
                            system_flag=h["system_flag"])
    state.update(reference=ref, form=None, handoff=None, prefill={})
    routing.route_new_cases(conn, now)  # during working hours the case goes to a staff member at once

    if h["case_type"] == "Booking":
        text = f"Your enquiry is recorded. Our team will contact you. Reference: {ref}."
    else:
        text = f"Your {h['case_type'].lower()} is sent to our team. Reference: {ref}."  # query or complaint
    return [], [_reply(conn, state, f"{text} {cases.reply_time_text(now)}", now)]
