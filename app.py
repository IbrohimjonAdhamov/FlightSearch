from datetime import datetime
from contextlib import closing
import json
import os
import re
import secrets
import sqlite3

from flask import Flask, jsonify, redirect, render_template, request, session, url_for
from search import VALID_SORT_FIELDS, search_flights, to_airport_code, is_valid_date
import requests
from live import (
    fetch_airports,
    fetch_booking_links,
    fetch_live_flights,
    find_round_trip_ignav_id,
)

app = Flask(__name__)
os.makedirs(app.instance_path, exist_ok=True)


def load_secret_key():
    configured_key = os.environ.get("SECRET_KEY")
    if configured_key:
        return configured_key

    key_path = os.path.join(app.instance_path, "secret_key")
    try:
        with open(key_path, encoding="utf-8") as key_file:
            return key_file.read()
    except FileNotFoundError:
        secret_key = secrets.token_hex(32)
        try:
            with open(key_path, "x", encoding="utf-8") as key_file:
                key_file.write(secret_key)
            return secret_key
        except FileExistsError:
            with open(key_path, encoding="utf-8") as key_file:
                return key_file.read()


app.config["SECRET_KEY"] = load_secret_key()
app.config["DATABASE"] = os.environ.get(
    "DATABASE_PATH",
    os.path.join(app.instance_path, "users.sqlite3"),
)


def init_db():
    database_directory = os.path.dirname(app.config["DATABASE"])
    if database_directory:
        os.makedirs(database_directory, exist_ok=True)
    with closing(sqlite3.connect(app.config["DATABASE"])) as db:
        with db:
            db.execute(
                """
                CREATE TABLE IF NOT EXISTS users (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    email TEXT NOT NULL UNIQUE COLLATE NOCASE,
                    password_hash TEXT NOT NULL
                )
                """
            )


init_db()


@app.route("/")
def hello():
    return render_template("index.html", user_email=session.get("user_email"))


@app.route("/signup", methods=["GET", "POST"])
def signup():
    error = None
    email = ""
    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")

        if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email):
            error = "Enter a valid email address."
        elif len(password) < 8:
            error = "Password must be at least 8 characters."
        else:
            from werkzeug.security import generate_password_hash

            try:
                with closing(sqlite3.connect(app.config["DATABASE"])) as db:
                    with db:
                        db.execute(
                            "INSERT INTO users (email, password_hash) VALUES (?, ?)",
                            (email, generate_password_hash(password)),
                        )
            except sqlite3.IntegrityError:
                error = "An account with that email already exists."
            else:
                session.clear()
                session["user_email"] = email
                return redirect(url_for("hello"))

    return render_template("signup.html", error=error, email=email)


@app.route("/login", methods=["GET", "POST"])
def login():
    error = None
    email = ""
    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")
        with closing(sqlite3.connect(app.config["DATABASE"])) as db:
            db.row_factory = sqlite3.Row
            user = db.execute(
                "SELECT email, password_hash FROM users WHERE email = ?",
                (email,),
            ).fetchone()

        from werkzeug.security import check_password_hash

        if user is None or not check_password_hash(user["password_hash"], password):
            error = "Invalid email or password."
        else:
            session.clear()
            session["user_email"] = user["email"]
            return redirect(url_for("hello"))

    return render_template("login.html", error=error, email=email)


@app.route("/logout", methods=["POST"])
def logout():
    session.clear()
    return redirect(url_for("hello"))


def parse_flight_signature(value):
    if not value or len(value) > 10000:
        return None
    try:
        signature = json.loads(value)
    except (TypeError, ValueError):
        return None
    if (
        not isinstance(signature, list)
        or not signature
        or len(signature) > 20
        or any(
            not isinstance(segment, list)
            or len(segment) != 6
            or any(not isinstance(field, str) for field in segment)
            for segment in signature
        )
    ):
        return None
    return signature


@app.route("/airport-search")
def airport_search():
    query = request.args.get("q", "").strip()
    if len(query) < 2:
        return jsonify([])
    if len(query) > 100:
        return jsonify({"error": "Search text is too long."}), 400

    try:
        airports = fetch_airports(query, limit=10)
    except (requests.RequestException, RuntimeError):
        app.logger.exception("Airport lookup failed")
        return jsonify({"error": "Airport suggestions are unavailable."}), 502
    return jsonify(airports)


@app.route("/search")
def find_flight():
    origin = request.args.get("origin", "")
    destination = request.args.get("destination", "")
    origin = to_airport_code(origin)
    destination = to_airport_code(destination)
    date = request.args.get("date", "")
    sort_by = request.args.get("sort_by", "price")
    return_date = request.args.get("return_date", "")
    cabin_class = request.args.get("cabin_class", "economy")

    if not origin or not destination:
        return render_template("results.html", results=[], error="Origin and destination are required."), 400
    if not is_valid_date(date):
        return render_template("results.html", results=[], error="Invalid departure date."), 400
    if return_date and not is_valid_date(return_date):
        return render_template("results.html", results=[], error="Invalid return date."), 400
    today = datetime.today().strftime("%Y-%m-%d")
    if date < today:
        return render_template("results.html", results=[], error="Departure date cannot be in the past."), 400
    if return_date and return_date < date:
        return render_template("results.html", results=[], error="Return date is before departure date."), 400
    if sort_by not in VALID_SORT_FIELDS:
        return render_template("results.html", results=[], error="Invalid sort option."), 400
    if cabin_class not in {"economy", "business"}:
        return render_template("results.html", results=[], error="Invalid cabin class."), 400

    try:
        adults = int(request.args.get("adults", "1"))
        children = int(request.args.get("children", "0"))
        infants_in_seat = int(request.args.get("infants_in_seat", "0"))
        infants_on_lap = int(request.args.get("infants_on_lap", "0"))
    except ValueError:
        return render_template("results.html", results=[], error="Passenger counts must be whole numbers."), 400

    passenger_counts = (adults, children, infants_in_seat, infants_on_lap)
    if adults < 1 or any(count < 0 for count in passenger_counts[1:]):
        return render_template("results.html", results=[], error="Enter at least one adult and non-negative passenger counts."), 400
    if sum(passenger_counts) > 9:
        return render_template("results.html", results=[], error="A search can include at most 9 travelers."), 400
    if infants_on_lap > adults:
        return render_template("results.html", results=[], error="Lap infants cannot outnumber adults."), 400

    round_trip_results = None
    search_options = {
        "adults": adults,
        "children": children,
        "infants_in_seat": infants_in_seat,
        "infants_on_lap": infants_on_lap,
        "cabin_class": cabin_class,
    }
    try:
        live = fetch_live_flights(origin, destination, date, **search_options)
        results = search_flights(
            live, origin, destination, date, sorting_by=sort_by
        )
        if return_date:
            return_live = fetch_live_flights(
                destination, origin, return_date, **search_options
            )
            return_results = search_flights(
                return_live,
                destination,
                origin,
                return_date,
                sorting_by=sort_by,
            )
            round_trip_results = {
                "departures": results,
                "returns": return_results,
            }
            results = []
    except (requests.RequestException, RuntimeError):
        app.logger.exception("Live flight search failed")
        return render_template("results.html", results=[], error="Flight service is unavailable. Try again later."), 502
    return render_template(
        "results.html",
        results=results,
        round_trip_results=round_trip_results,
    )


@app.route("/booking-links", methods=["POST"])
def booking_links():
    ignav_id = request.form.get("ignav_id", "").strip()
    departure_id = request.form.get("departure_ignav_id", "").strip()
    return_id = request.form.get("return_ignav_id", "").strip()
    if not ignav_id and not (departure_id and return_id):
        return render_template(
            "booking_links.html",
            error="Select a flight before requesting booking links.",
            booking_options=[],
            missing_booking_groups=[],
            separate_legs=False,
        ), 400

    round_trip_note = None
    if departure_id and return_id:
        departure_signature = parse_flight_signature(
            request.form.get("departure_signature", "")
        )
        return_signature = parse_flight_signature(
            request.form.get("return_signature", "")
        )
        origin = to_airport_code(request.form.get("origin", ""))
        destination = to_airport_code(request.form.get("destination", ""))
        departure_date = request.form.get("departure_date", "")
        return_date = request.form.get("return_date", "")

        if (
            departure_signature
            and return_signature
            and re.fullmatch(r"[A-Z0-9]{3}", origin)
            and re.fullmatch(r"[A-Z0-9]{3}", destination)
            and is_valid_date(departure_date)
            and is_valid_date(return_date)
        ):
            try:
                round_trip_id = find_round_trip_ignav_id(
                    origin=origin,
                    destination=destination,
                    departure_date=departure_date,
                    return_date=return_date,
                    departure_signature=departure_signature,
                    return_signature=return_signature,
                    adults=int(request.form.get("adults", "1")),
                    children=int(request.form.get("children", "0")),
                    infants_in_seat=int(
                        request.form.get("infants_in_seat", "0")
                    ),
                    infants_on_lap=int(
                        request.form.get("infants_on_lap", "0")
                    ),
                    cabin_class=request.form.get("cabin_class", "economy"),
                )
                if round_trip_id:
                    round_trip_data = fetch_booking_links(round_trip_id)
                    if round_trip_data["booking_options"]:
                        booking_options = round_trip_data["booking_options"]
                        separate_legs = any(
                            not {"outbound", "inbound"}.issubset(
                                set(option.get("legs", []))
                            )
                            for option in booking_options
                        )
                        return render_template(
                            "booking_links.html",
                            error=None,
                            booking_options=booking_options,
                            missing_booking_groups=[],
                            separate_legs=separate_legs,
                            round_trip_note=None,
                        )
                    round_trip_note = (
                        "No combined booking offer was found; showing separate "
                        "flight booking options."
                    )
                else:
                    round_trip_note = (
                        "The selected flights were not available as a combined "
                        "round trip; showing separate flight booking options."
                    )
            except (requests.RequestException, RuntimeError, ValueError):
                app.logger.exception("Combined round-trip booking lookup failed")
                round_trip_note = (
                    "A combined booking could not be verified; showing separate "
                    "flight booking options."
                )
        else:
            round_trip_note = (
                "A combined booking could not be verified; showing separate "
                "flight booking options."
            )

    try:
        if departure_id and return_id:
            booking_options = []
            missing_booking_groups = []
            for label, selected_id in (
                ("Departure", departure_id),
                ("Return", return_id),
            ):
                data = fetch_booking_links(selected_id)
                if not data["booking_options"]:
                    missing_booking_groups.append(label)
                    continue
                for option in data["booking_options"]:
                    option["display_label"] = label
                    booking_options.append(option)
        else:
            data = fetch_booking_links(ignav_id)
            booking_options = data["booking_options"]
            missing_booking_groups = []
    except (requests.RequestException, RuntimeError):
        app.logger.exception("Booking-link lookup failed")
        return render_template(
            "booking_links.html",
            error="Booking links are unavailable. Try again later.",
            booking_options=[],
            missing_booking_groups=[],
            separate_legs=False,
            round_trip_note=round_trip_note,
        ), 502

    return render_template(
        "booking_links.html",
        error=None,
        booking_options=booking_options,
        missing_booking_groups=missing_booking_groups,
        separate_legs=bool(departure_id and return_id),
        round_trip_note=round_trip_note,
    )

if __name__ == "__main__":
    app.run(debug=True)