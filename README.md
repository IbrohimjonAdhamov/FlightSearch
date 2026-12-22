# FlightSearch

## Accounts

Sign up with an email address and a password of at least 8 characters, then log
in from the flight search page. Accounts are stored in `instance/users.sqlite3`;
passwords are saved as Werkzeug password hashes, not plain text.

The app generates and stores a local session signing key in `instance/` on first
run. Set the `SECRET_KEY` environment variable to a strong, persistent secret
when deploying the app. Keep the `instance/` directory private and backed up if
you need to retain registered accounts.