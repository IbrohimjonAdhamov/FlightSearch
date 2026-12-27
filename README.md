# FlightSearch

## Accounts

Sign up with an email address and a password of at least 8 characters, then log
in from the flight search page. Accounts are stored in `instance/users.sqlite3`;
passwords are saved as Werkzeug password hashes, not plain text.

The app generates and stores a local session signing key in `instance/` on first
run. Set the `SECRET_KEY` environment variable to a strong, persistent secret
when deploying the app. Keep the `instance/` directory private and backed up if
you need to retain registered accounts.

## Flight results

Set `IGNAV_API_KEY` in the environment (or a local `.env` file) to enable live
fare and booking-link searches.

Round-trip searches show all returned one-way departure and return options.
Their combined price is an estimate because the legs may be separate tickets;
the seller confirms final prices and availability. Use **View booking options**
to retrieve links for both selected legs. Flight details show each segment,
stop duration, airport changes, arrival dates, and baggage allowance when
reported by the fare source.

The search form supports economy or business cabin, adults, children, and
infants with or without their own seat. Traveler/ticket and seat totals are
calculated from those counts. Searches allow at most 9 travelers.