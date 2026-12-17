"""Website (website/index.html) must show the same facts as the chatbot's seed data."""

import json
import re
from pathlib import Path

from core.fare import base_fare, extra_km_charge, format_rupees
from core.seed import FAQS, VEHICLES

HTML = (Path(__file__).resolve().parent.parent / "website" / "index.html").read_text(encoding="utf-8")
JS = (Path(__file__).resolve().parent.parent / "website" / "chat.js").read_text(encoding="utf-8")


def test_vehicle_rates_match_seed():
    rows = re.findall(r'<tr data-vehicle="([^"]+)">.*?<td>([^<]+)</td><td>₹(\d+)/km</td><td>₹(\d+)/km</td>', HTML)
    assert [(n, p, int(s), int(b)) for n, p, s, b in rows] == [(n, p, s, s + 1) for n, p, s in VEHICLES]


def test_fare_example_matches_calculator():
    total = base_fare(600, 22) + extra_km_charge(600, 650, 22)
    assert format_rupees(total) == "Rs 14,350"
    assert "= <strong>₹14,350</strong>" in HTML


def test_contacts_and_policies_present():
    for text in ("+91 9958155377", "+91 9958777249", "souravtours@hotmail.com", "wa.me/919958155377",
                 "UPI, bank transfers, cash and cards"):
        assert text in HTML
    refund = dict((q, a) for q, a, _ in FAQS)["Can I cancel my booking and get a refund?"]
    assert "fully refundable" in refund and "fully refundable" in HTML


def test_chat_widget_points_to_streamlit_embed():
    assert 'data-open-chat' in HTML and 'id="chat-panel"' in HTML
    assert re.search(r'const CHAT_BASE = LOCAL \? "http://localhost:8501/" : "https://[^"]+/"', JS)
    assert 'embed: "true"' in JS and 'widget: "1"' in JS


def test_vehicle_cards_match_seed():
    cards = re.findall(r'data-card-vehicle="([^"]+)">.*?<strong>([^<]+)</strong><span>₹(\d+)/km</span>', HTML)
    assert [(n, int(r)) for n, _, r in cards] == [(n, s) for n, _, s in VEHICLES]
    assert all(n == name for n, name, _ in cards)


def test_every_vehicle_photo_is_credited():
    # Wikimedia photos need a credit, kept on credits.html and linked from the footer. A photo
    # without one must be the owner's own (then add its slug to OWN_PHOTOS), so a free photo never
    # goes up without its credit line.
    OWN_PHOTOS = {"hero", "urbania"}  # urbania.jpg was supplied by the user, not taken from Wikimedia
    web = Path(__file__).resolve().parent.parent / "website"
    credits_page = (web / "credits.html").read_text(encoding="utf-8")
    photos = {p.stem for p in (web / "images").glob("*.jpg")} - OWN_PHOTOS
    credited = set(re.findall(r'data-credit="([^"]+)"', credits_page))
    assert photos and photos == credited
    assert 'href="credits.html"' in HTML
    for slug in photos:
        assert f'src="images/{slug}.jpg"' in HTML


def test_footer_staff_login_uses_chat_base():
    assert "data-staff-link" in HTML
    assert 'querySelector("[data-staff-link]").href = CHAT_BASE + "staff"' in JS


def test_prefill_from_link_checks_every_value():
    from datetime import date
    from core.bot import prefill_from_link
    names = [n for n, _, _ in VEHICLES]
    today = date(2026, 11, 24)
    good = prefill_from_link({"dest": " Jaipur ", "date": "2026-12-10", "pax": "6", "vehicle": "Ertiga"}, names, today)
    assert good == {"destination": "Jaipur", "travel_date": date(2026, 12, 10), "passengers": 6,
                    "preferred_vehicle": "Ertiga"}
    bad = prefill_from_link({"date": "2026-01-01", "pax": "999", "vehicle": "Bus<script>"}, names, today)
    assert bad == {}
    assert prefill_from_link({"date": "not-a-date", "pax": "-3"}, names, today) == {}
    assert len(prefill_from_link({"dest": "x" * 500}, names, today)["destination"]) == 100
    assert prefill_from_link({"from": " Karol Bagh "}, names, today) == {"pickup_location": "Karol Bagh"}


def test_chat_widget_mode_hides_title_and_staff_login(tmp_path, monkeypatch):
    import streamlit as st
    from streamlit.testing.v1 import AppTest
    import core.db
    st.cache_resource.clear()
    monkeypatch.setattr(core.db, "DB_PATH", tmp_path / "test.db")
    root = Path(__file__).resolve().parent.parent
    normal = AppTest.from_file(str(root / "app.py"), default_timeout=20).run()
    assert normal.title and "Staff login" in [b.label for b in normal.button]
    widget = AppTest.from_file(str(root / "app.py"), default_timeout=20)
    widget.query_params["widget"] = "1"
    widget.run()
    assert not widget.exception and not widget.title
    assert "Staff login" not in [b.label for b in widget.button]
    assert "Book a trip" in [b.label for b in widget.button]


def test_enquiry_link_opens_prefilled_booking_form(tmp_path, monkeypatch):
    import streamlit as st
    from streamlit.testing.v1 import AppTest
    import core.db
    st.cache_resource.clear()
    monkeypatch.setattr(core.db, "DB_PATH", tmp_path / "test.db")
    app = AppTest.from_file(str(Path(__file__).resolve().parent.parent / "app.py"), default_timeout=20)
    for k, v in {"widget": "1", "book": "1", "dest": "Jaipur", "pax": "6", "vehicle": "Ertiga"}.items():
        app.query_params[k] = v
    app.run()
    assert not app.exception
    assert next(t for t in app.text_input if t.label.startswith("Destination")).value == "Jaipur"
    assert next(n for n in app.number_input if n.label == "Passengers").value == 6
    assert next(s for s in app.selectbox if s.label == "Preferred vehicle").value == "Ertiga"


def test_bigger_vehicle_link_marks_the_enquiry(tmp_path, monkeypatch):
    # Quote for a group too big for one vehicle -> "Ask for a bigger vehicle" -> staff see that reason
    import streamlit as st
    from streamlit.testing.v1 import AppTest
    import core.db
    st.cache_resource.clear()
    monkeypatch.setattr(core.db, "DB_PATH", tmp_path / "test.db")
    app = AppTest.from_file(str(Path(__file__).resolve().parent.parent / "app.py"), default_timeout=20)
    for k, v in {"widget": "1", "book": "1", "dest": "Jaipur", "pax": "20", "need": "bigger"}.items():
        app.query_params[k] = v
    app.run()
    assert not app.exception
    assert app.session_state["chat"]["handoff"]["reason"].startswith("Booking enquiry: bigger vehicle")
    assert any("bigger vehicle" in i.value for i in app.info)


def test_complaint_link_opens_the_complaint_form(tmp_path, monkeypatch):
    import streamlit as st
    from streamlit.testing.v1 import AppTest
    import core.db
    st.cache_resource.clear()
    monkeypatch.setattr(core.db, "DB_PATH", tmp_path / "test.db")
    app = AppTest.from_file(str(Path(__file__).resolve().parent.parent / "app.py"), default_timeout=20)
    app.query_params["widget"] = "1"
    app.query_params["complaint"] = "1"
    app.run()
    assert not app.exception
    assert app.session_state["chat"]["handoff"]["case_type"] == "Complaint"
    assert any(t.label.startswith("What went wrong") for t in app.text_area)


def test_chat_js_top_level_names_are_unique():
    # A repeated top-level name is a SyntaxError that stops the whole script: the chat panel,
    # the enquiry bar and the carousel would all stop working.
    names = re.findall(r"^(?:const|let|var|function)\s+(\w+)", JS, flags=re.MULTILINE)
    assert len(names) == len(set(names)), sorted(n for n in names if names.count(n) > 1)


def test_fare_estimator_uses_the_fares_table():
    # The estimator has no rates of its own: chat.js reads them from the table checked above,
    # and the form stays hidden until chat.js has filled it (so no broken form without JavaScript).
    assert re.search(r'<form class="estimator" id="estimator"[^>]*hidden>', HTML)
    assert 'querySelectorAll("tr[data-vehicle]")' in JS
    assert 'km * Number(estimator.vehicle.value)' in JS
    assert "Plus tolls, parking, state taxes, driver allowance and applicable GST." in HTML
    assert base_fare(600, 22) == 13200  # what the page shows for its default Innova Crysta, 600 km


def test_hero_globe_is_wired_up():
    # The globe takes its vehicles from the fares table (no second copy of the rates), opens the
    # booking form with the clicked vehicle, and stays hidden until the map has loaded.
    web = Path(__file__).resolve().parent.parent / "website"
    globe_js = (web / "globe.js").read_text(encoding="utf-8")
    assert re.search(r'<div class="globe-stage" id="globe-stage" hidden>', HTML)
    assert 'querySelectorAll("tr[data-vehicle]")' in globe_js
    assert 'openChat(g, { book: "1", vehicle: v.name })' in globe_js
    assert globe_js.lstrip().startswith("//") and "(function () {" in globe_js  # names cannot clash with chat.js
    # External scripts are pinned and checked, and globe.js runs after chat.js (it calls openChat)
    for lib in ("d3-array@3.2.4", "d3-geo@3.1.1"):
        assert re.search(rf'<script src="https://cdn\.jsdelivr\.net/npm/{re.escape(lib)}/[^"]+" integrity="sha256-[^"]+" crossorigin="anonymous">', HTML)
    assert HTML.index('src="chat.js') < HTML.index('src="globe.js')
    # Map data: India is present and the map is credited
    world = json.loads((web / "world.json").read_text(encoding="utf-8"))
    assert any(f["id"] == "IND" for f in world["features"])
    assert "Natural Earth" in (web / "credits.html").read_text(encoding="utf-8")


def test_distances_file_feeds_quote_panel():
    import json
    distances = json.loads((Path(__file__).resolve().parent.parent / "website" / "distances.json").read_text(encoding="utf-8"))
    assert distances["Manali"]["km"] == 540 and distances["Delhi"]["km"] == 0
    assert all(d["km"] > 0 and 8 < d["lat"] < 37 and 68 < d["lon"] < 98 for p, d in distances.items() if p != "Delhi")
    assert 'id="quote"' in HTML and 'list="places"' in HTML and 'fetch("distances.json")' in JS
