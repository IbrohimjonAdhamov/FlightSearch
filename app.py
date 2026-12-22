from datetime import datetime
from contextlib import closing
import os
import re
import secrets
import sqlite3

from flask import Flask, redirect, render_template, request, session, url_for
from search import VALID_SORT_FIELDS, search_flights, to_airport_code, is_valid_date
import requests
from live import fetch_live_flights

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
app.config["DATABASE"] = os.path.join(app.instance_path, "users.sqlite3")


def init_db():
    os.makedirs(os.path.dirname(app.config["DATABASE"]), exist_ok=True)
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


@app.route("/search")
def find_flight():
    origin = request.args.get("origin", "")
    destination = request.args.get("destination", "")
    origin = to_airport_code(origin)
    destination = to_airport_code(destination)
    date = request.args.get("date", "")
    sort_by = request.args.get("sort_by", "price")
    return_date = request.args.get("return_date", "")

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

    return_results = []
    try:
        live = fetch_live_flights(origin, destination, date)
        results = search_flights(live, origin, destination, date, sorting_by=sort_by)
        if return_date:
            live = fetch_live_flights(destination, origin, return_date)
            return_results = search_flights(live, destination, origin, return_date, sorting_by=sort_by)
    except (requests.RequestException, RuntimeError):
        return render_template("results.html", results=[], error="Flight service is unavailable. Try again later."), 502
    return render_template("results.html", results=results, return_results=return_results)

if __name__ == "__main__":
    app.run(debug=True)