"""Chat tests from the final draft (T-series) and the handoff workflow (H-series)."""

from datetime import date, datetime, timedelta

import pytest

from core import ai, bot, cases, rules

DAY = datetime(2026, 11, 24, 11, 0)     # Tuesday 11 AM, inside working hours
NIGHT = datetime(2026, 11, 24, 22, 0)   # 10 PM


@pytest.fixture(autouse=True)
def offline_ai(monkeypatch):
    monkeypatch.setenv("AI_PROVIDER", "offline")


def say(conn, state, text, now=DAY):
    return bot.handle_message(conn, state, text, now)[0]["text"]


def booking_form(**changes):
    form = {"name": "Rahul Test", "mobile": "9876543210", "email": "", "destination": "Jaipur",
            "travel_date": date(2026, 12, 10), "service_type": "Outstation trip", "consent": True}
    form.update(changes)
    return form


def case_row(conn, ref):
    return conn.execute("SELECT * FROM cases WHERE reference = ?", (ref,)).fetchone()


# ---------- Answers from rules, FAQ and fare ----------

def test_T4_self_drive(conn):
    assert say(conn, bot.new_state(), "Do you have self-drive?") == "No. All our vehicles come with a chauffeur."


def test_T7_cancel(conn):
    reply = say(conn, bot.new_state(), "Can I cancel?")
    assert "token payment is fully refundable" in reply


def test_night_charge_question_gets_charges_answer(conn):
    for q in ("night me travel ka extra lagta hai?", "raat ko travel ka extra lagta hai?"):
        assert "Night charges" in say(conn, bot.new_state(), q)


def test_two_part_question_gets_both_answers(conn):
    reply = say(conn, bot.new_state(), "Advance kitna dena hoga aur cancel karne pe refund milega?")
    assert "20% of the total booking amount" in reply and "fully refundable" in reply


def test_T13_hinglish_fare(conn):
    reply = say(conn, bot.new_state(), "Innova ka 600 km ka kitna lagega?")
    assert "Rs 13,200" in reply and "indicative base fare" in reply


def test_fare_with_extra_km_in_chat(conn):
    reply = say(conn, bot.new_state(), "Innova Crysta 600 km agreed, 650 km travelled, what is the fare?")
    assert "Rs 14,350" in reply


def test_fare_without_km_asks_for_km(conn):
    reply = say(conn, bot.new_state(), "What is the rate of Ertiga?")
    assert "Rs 16/km" in reply and "Rs 17/km" in reply and "kilometres" in reply


def test_local_rental_faq(conn):
    assert "Crysta ₹2,500" in say(conn, bot.new_state(), "local rental fare?")


# ---------- Handoff triggers ----------

def test_T5_availability_not_confirmed(conn):
    state = bot.new_state()
    reply = say(conn, state, "Is Innova free on 5 Dec?")
    assert "can't confirm vehicle availability" in reply
    assert state["form"] == "booking"
    assert conn.execute("SELECT count(*) FROM cases").fetchone()[0] == 0  # nothing saved before the form


def test_T6_goa_package(conn):
    state = bot.new_state()
    reply = say(conn, state, "I want a Goa tour package")
    assert "We organise each trip" in reply and state["form"] == "booking"


def test_H2_call_me(conn):
    state = bot.new_state()
    reply = say(conn, state, "Please call me")
    assert state["form"] == "contact" and "team" in reply


def test_H9_complaint_high_priority(conn):
    state = bot.new_state()
    say(conn, state, "Driver was late and rude")
    errors, _ = bot.submit_form(conn, state, {"mobile": "9876543210", "consent": True}, DAY)
    assert errors == []
    row = case_row(conn, state["reference"])
    assert row["type"] == "Complaint" and row["priority"] == "High"


def test_complaint_button_asks_what_went_wrong(conn):
    # "Raise a complaint" (chat or website): no chat message, so the form asks for the details
    state = bot.new_state()
    bot.open_complaint_form(state)
    assert state["form"] == "contact"
    errors, _ = bot.submit_form(conn, state, {"mobile": "9876543210", "consent": True, "details": " "}, DAY)
    assert "Please tell us what went wrong." in errors and not state["reference"]
    errors, replies = bot.submit_form(conn, state, {"mobile": "9876543210", "consent": True,
                                                    "details": "STS-0003: the car came 2 hours late"}, DAY)
    assert errors == [] and "Your complaint is sent" in replies[0]["text"]
    row = case_row(conn, state["reference"])
    assert row["type"] == "Complaint" and row["priority"] == "High"
    assert "the car came 2 hours late" in " ".join(cases.customer_texts(conn, state["conversation_id"]))


def test_booking_extra_information_is_optional_and_saved(conn):
    state = bot.new_state()
    bot.open_booking_form(state)
    errors, _ = bot.submit_form(conn, state, booking_form(details="x" * (rules.MAX_CHARS + 1)), DAY)
    assert errors and not state["reference"]
    errors, _ = bot.submit_form(conn, state, booking_form(details="We carry 2 big suitcases"), DAY)
    assert errors == [] and state["reference"]
    assert "2 big suitcases" in " ".join(cases.customer_texts(conn, state["conversation_id"]))
    state = bot.new_state()  # left empty: no error and no extra message
    bot.open_booking_form(state)
    assert bot.submit_form(conn, state, booking_form(details=""), DAY)[0] == []


def test_H1_unknown_twice(conn):
    state = bot.new_state()
    assert "didn't understand" in say(conn, state, "asdf qwerty")
    say(conn, state, "zzz blah")
    assert state["form"] == "contact" and state["handoff"]["reason"] == "Not understood twice"


def test_system_error_hands_over(conn, monkeypatch):
    def broken(text):
        raise ai.AIError("timeout")
    monkeypatch.setattr(ai, "classify", broken)
    state = bot.new_state()
    say(conn, state, "something the rules do not catch")
    assert state["form"] == "contact" and state["handoff"]["system_flag"]


# ---------- Case creation ----------

def test_H3_no_consent_no_case(conn):
    state = bot.new_state()
    say(conn, state, "call me")
    errors, replies = bot.submit_form(conn, state, {"mobile": "9876543210", "consent": False}, DAY)
    assert errors and not replies
    assert conn.execute("SELECT count(*) FROM cases").fetchone()[0] == 0


def test_contact_needs_mobile_or_email(conn):
    state = bot.new_state()
    say(conn, state, "call me")
    errors, _ = bot.submit_form(conn, state, {"consent": True}, DAY)
    assert "Please give a mobile number or an email." in errors
    errors, _ = bot.submit_form(conn, state, {"email": "a@b.com", "consent": True}, DAY)
    assert errors == [] and state["reference"] == "STS-0001"


def test_T12_missing_required_field(conn):
    state = bot.new_state()
    say(conn, state, "I want to book a car")
    errors, _ = bot.submit_form(conn, state, booking_form(destination=""), DAY)
    assert "Destination is required." in errors
    assert conn.execute("SELECT count(*) FROM cases").fetchone()[0] == 0


def test_booking_saved_with_reference(conn):
    state = bot.new_state()
    say(conn, state, "I want to book a car")
    errors, replies = bot.submit_form(conn, state, booking_form(), DAY)
    assert errors == []
    assert "Your enquiry is recorded. Our team will contact you. Reference: STS-0001." in replies[0]["text"]
    row = case_row(conn, "STS-0001")
    assert row["type"] == "Booking" and row["booking_stage"] is None
    # Created at 11 AM, so auto-routing assigns it straight away (step 6).
    assert row["status"] == "Assigned" and row["assigned_staff_id"] is not None
    contact = conn.execute("SELECT * FROM contacts WHERE case_id = ?", (row["case_id"],)).fetchone()
    assert contact["mobile"] == "+919876543210" and contact["consent_at"]


def test_T10_travel_tomorrow_high(conn):
    state = bot.new_state()
    bot.open_booking_form(state)
    bot.submit_form(conn, state, booking_form(travel_date=DAY.date() + timedelta(days=1)), DAY)
    assert case_row(conn, state["reference"])["priority"] == "High"


def test_priority_medium_and_low(conn):
    for days, expected in ((5, "Medium"), (10, "Low")):
        state = bot.new_state()
        bot.open_booking_form(state)
        bot.submit_form(conn, state, booking_form(travel_date=DAY.date() + timedelta(days=days)), DAY)
        assert case_row(conn, state["reference"])["priority"] == expected


def test_T8_H7_after_hours(conn):
    state = bot.new_state()
    say(conn, state, "call me", NIGHT)
    _, replies = bot.submit_form(conn, state, {"mobile": "9876543210", "consent": True}, NIGHT)
    assert case_row(conn, state["reference"])["after_hours"] == 1
    assert "from 9 AM on the next working day" in replies[0]["text"]


def test_T9_duplicate_mobile(conn):
    for _ in range(2):
        state = bot.new_state()
        bot.open_booking_form(state)
        bot.submit_form(conn, state, booking_form(), DAY)
    assert case_row(conn, "STS-0001")["duplicate_flag"] == 0
    assert case_row(conn, "STS-0002")["duplicate_flag"] == 1


def test_messages_after_handoff_go_to_same_case(conn):
    state = bot.new_state()
    say(conn, state, "call me")
    bot.submit_form(conn, state, {"mobile": "9876543210", "consent": True}, DAY)
    reply = say(conn, state, "Any update?")
    assert "added to STS-0001" in reply
    conv = conn.execute("SELECT conversation_id FROM cases WHERE reference='STS-0001'").fetchone()[0]
    texts = [r["text"] for r in conn.execute("SELECT text FROM messages WHERE conversation_id=? AND sender='customer'", (conv,))]
    assert texts == ["call me", "Any update?"]


# ---------- Limits and feedback ----------

def test_H11_long_message(conn):
    state = bot.new_state()
    reply = bot.handle_message(conn, state, "a" * 501, DAY)[0]
    assert "under 500 characters" in reply["text"] and reply["id"] is None
    assert conn.execute("SELECT count(*) FROM messages").fetchone()[0] == 0


def test_rate_limit_20_per_10_minutes(conn):
    state = bot.new_state()
    for i in range(20):
        bot.handle_message(conn, state, "hi", DAY + timedelta(seconds=i))
    assert "too many messages" in say(conn, state, "hi", DAY + timedelta(minutes=5))
    assert "How can I help" in say(conn, state, "hi", DAY + timedelta(minutes=11))  # window passed


@pytest.mark.parametrize("text", ["hi", "Hii", "hello ji", "Hi sir", "hlo", "Namaste", "good morning team"])
def test_greeting_does_not_ask_for_details(conn, text):
    state = bot.new_state()
    reply = say(conn, state, text, DAY)
    assert reply == bot.GREETING_REPLY
    for word in ("name", "mobile", "destination", "travel date"):
        assert word not in reply.lower()
    assert state["form"] is None and state["handoff"] is None  # no form opened
    assert "mobile" not in bot.WELCOME.lower()


def test_greeting_with_request_is_not_just_a_greeting(conn):
    state = bot.new_state()
    say(conn, state, "hi, I want to book a car", DAY)
    assert state["form"] == "booking"  # a real request still opens the booking form


def test_H10_thumbs_down_saved(conn):
    from core.cases import save_feedback
    state = bot.new_state()
    reply = bot.handle_message(conn, state, "Can I cancel?", DAY)[0]
    save_feedback(conn, reply["id"], "down", DAY)
    assert conn.execute("SELECT rating FROM feedback").fetchone()[0] == "down"


def test_bot_never_says_booking_confirmed(conn):
    state = bot.new_state()
    replies = [say(conn, state, t) for t in ("I want to book a car", "Is Fortuner available tomorrow?")]
    _, done = bot.submit_form(conn, state, booking_form(), DAY)
    for text in replies + [done[0]["text"]]:
        assert "booking is confirmed" not in text.lower()


# ---------- Group size and AI answers ----------

def test_group_size_answered_without_staff(conn):
    state = bot.new_state()
    reply = say(conn, state, "12 member ke liye vehicle")
    assert "Tempo Traveller" in reply and "Urbania" in reply and "Ertiga" not in reply
    assert state["form"] is None


def test_group_size_too_big_suggests_two_vehicles(conn):
    assert "more than one vehicle" in say(conn, bot.new_state(), "20 log hain")


def test_group_size_shown_before_booking_form(conn):
    state = bot.new_state()
    reply = say(conn, state, "12 log ke liye gaadi chahiye")
    assert "Tempo Traveller" in reply and state["form"] == "booking"


def test_ai_answers_general_question(conn, monkeypatch):
    seen = {}
    monkeypatch.setattr(ai, "answer", lambda q, facts: seen.update(facts=facts) or "Yes, all vehicles have AC.")
    state = bot.new_state()
    assert say(conn, state, "Are pets allowed?") == "Yes, all vehicles have AC."
    assert "Urbania" in seen["facts"] and state["form"] is None and state["unknown_count"] == 0


def test_ai_unsure_falls_back(conn, monkeypatch):
    monkeypatch.setattr(ai, "answer", lambda q, facts: None)
    assert "didn't understand" in say(conn, bot.new_state(), "asdf qwerty")


def test_group_size_with_trip_also_opens_booking_form(conn, monkeypatch):
    monkeypatch.setattr(ai, "classify", lambda t: {"intent": "booking", "fields": {"destination": "Agra"}})
    state = bot.new_state()
    reply = say(conn, state, "Mujhe Agra jaana hai, 5 log hain")
    assert "Ertiga" in reply and "Tempo Traveller" not in reply and state["form"] == "booking"
    assert state["prefill"]["destination"] == "Agra"


def test_group_size_question_alone_stays_in_chat(conn, monkeypatch):
    monkeypatch.setattr(ai, "classify", lambda t: {"intent": "booking", "fields": {"passengers": 12}})
    state = bot.new_state()
    assert "Tempo Traveller" in say(conn, state, "12 member ke liye vehicle") and state["form"] is None


# ---------- Fares by distance from Delhi ----------

def test_fare_to_known_place_one_way_and_round_trip(conn):
    reply = say(conn, bot.new_state(), "Delhi to Manali Tempo Traveller ka kitna lagega?")
    assert "about 540 km" in reply and "Rs 16,200 one way" in reply and "Rs 32,400 round trip" in reply
    assert "back to Delhi on your return day" in reply


def test_fare_to_place_without_vehicle_lists_all(conn):
    reply = say(conn, bot.new_state(), "Jaipur ka fare kitna hoga")
    assert "Ertiga: Rs 4,480 one way" in reply and "Fortuner" in reply


def test_unknown_place_still_asks_for_km(conn):
    assert "agreed round-trip kilometres" in say(conn, bot.new_state(), "Ertiga fare to Timbuktu")


def test_fare_between_two_places_uses_from_and_to(conn):
    reply = say(conn, bot.new_state(), "Jaipur to Agra Ertiga fare")
    assert reply.startswith("Jaipur to Agra is about 266 km") and "Rs 4,256 one way" in reply


def test_round_trip_hint_for_booking_form():
    from core.chat_fare import round_trip_hint
    assert round_trip_hint("Manali") == "Delhi to Manali and back is about 1,080 km, plus sightseeing km there."
    assert round_trip_hint("Timbuktu") == "" and round_trip_hint("") == ""
