# FlightSearch

## Accounts

Sign up with an email address and a password of at least 8 characters, then log
in from the flight search page. Accounts are stored in `instance/users.sqlite3`;
passwords are saved as Werkzeug password hashes, not plain text.

The app generates and stores a local session signing key in `instance/` on first
run. Set the `SECRET_KEY` environment variable to a strong, persistent secret
when deploying the app. Keep the `instance/` directory private and backed up if
you need to retain registered accounts.

## Deploying on Render

The repository includes a Render Blueprint (`render.yaml`) and production
dependencies (`requirements.txt`). Push the repository to GitHub, create a
Blueprint in Render from that repository, and provide `IGNAV_API_KEY` when
prompted. Render generates `SECRET_KEY` for the service.

The default free web service uses local SQLite storage, which is not durable
across all restarts or redeploys. To retain accounts, use persistent storage and
set `DATABASE_PATH` to a file on its mounted disk (for example,
`/var/data/users.sqlite3`), or migrate the account database to PostgreSQL.
Flight searches also use your provider API key, so monitor its usage before
sharing the public URL widely.

Live flight searches, airport suggestions, and booking lookups require a signed-in
account. Each account can use up to 10 provider request units in a rolling hour;
round-trip searches and booking lookups count for the provider calls they may make.

## Flight results

Set `IGNAV_API_KEY` in the environment (or a local `.env` file) to enable live
fare and booking-link searches.

City names for Tashkent, Istanbul, Seoul, New York, Toronto, and Paris are
translated to IATA airport or metro codes. Other locations can be entered using
their IATA airport or metro code.

Round-trip searches show all returned one-way departure and return options.
Their combined price is an estimate because the legs may be separate tickets;
when booking, the app checks whether the provider offers the selected flights
as one round trip. If not, it retrieves separate booking links for each leg.
Even a matched round trip may have separate purchase groups, depending on the
provider's offers. The seller confirms final prices and availability. Flight
details show each segment, stop duration, airport changes, arrival dates, and
baggage allowance when reported by the fare source.

The search form supports economy or business cabin, adults, children, and
infants with or without their own seat. Traveler/ticket and seat totals are
calculated from those counts. Searches allow at most 9 travelers.

Origin and destination autocomplete searches the flight provider's airport
catalog by airport, city, or country. Country searches suggest cities first;
select a city to see its airports, then select an airport to search using its
IATA code. You can also enter a 3-letter airport or metro code directly.