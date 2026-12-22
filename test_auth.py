import os
import sqlite3
import tempfile
import unittest
from contextlib import closing

from werkzeug.security import check_password_hash

from app import app, init_db


class AuthenticationTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.original_database = app.config["DATABASE"]
        app.config["DATABASE"] = os.path.join(self.temp_dir.name, "users.sqlite3")
        app.config["SECRET_KEY"] = "test-secret"
        app.config["TESTING"] = True
        init_db()
        self.client = app.test_client()

    def tearDown(self):
        app.config["DATABASE"] = self.original_database
        app.config["TESTING"] = False
        self.temp_dir.cleanup()

    def test_signup_hashes_password_and_signs_user_in(self):
        response = self.client.post(
            "/signup",
            data={"email": "  User@Example.com ", "password": "correct horse"},
        )

        self.assertEqual(response.status_code, 302)
        with self.client.session_transaction() as user_session:
            self.assertEqual(user_session["user_email"], "user@example.com")
        with closing(sqlite3.connect(app.config["DATABASE"])) as db:
            email, password_hash = db.execute(
                "SELECT email, password_hash FROM users"
            ).fetchone()
        self.assertEqual(email, "user@example.com")
        self.assertNotEqual(password_hash, "correct horse")
        self.assertTrue(check_password_hash(password_hash, "correct horse"))

    def test_signup_rejects_duplicate_email_and_short_password(self):
        self.client.post(
            "/signup",
            data={"email": "user@example.com", "password": "correct horse"},
        )
        duplicate = self.client.post(
            "/signup",
            data={"email": "USER@example.com", "password": "another password"},
        )
        short_password = self.client.post(
            "/signup",
            data={"email": "other@example.com", "password": "short"},
        )

        self.assertIn(b"already exists", duplicate.data)
        self.assertIn(b"at least 8 characters", short_password.data)

    def test_login_checks_password_and_logout_clears_session(self):
        self.client.post(
            "/signup",
            data={"email": "user@example.com", "password": "correct horse"},
        )
        self.client.post("/logout")
        bad_login = self.client.post(
            "/login",
            data={"email": "user@example.com", "password": "wrong password"},
        )
        good_login = self.client.post(
            "/login",
            data={"email": "USER@example.com", "password": "correct horse"},
        )

        self.assertIn(b"Invalid email or password", bad_login.data)
        self.assertEqual(good_login.status_code, 302)
        with self.client.session_transaction() as user_session:
            self.assertEqual(user_session["user_email"], "user@example.com")
        self.client.post("/logout")
        with self.client.session_transaction() as user_session:
            self.assertNotIn("user_email", user_session)


if __name__ == "__main__":
    unittest.main()
