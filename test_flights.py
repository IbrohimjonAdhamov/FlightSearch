import json
import os
import tempfile
import unittest
from unittest.mock import Mock, call, patch

from app import app, init_db
from live import (
    AIRPORT_CACHE,
    CACHE,
    convert_itinerary,
    fetch_airports,
    fetch_live_flights,
    find_round_trip_ignav_id,
    flight_segment_signature,
    normalize_booking_url,
    remove_duplicates,
)
from search import to_airport_code


def make_flight(origin, destination, date, airline, price, ignav_id, departure_time):
    return {
        "origin": origin,
        "destination": destination,
        "date": date,
        "departure_date": date,
        "airline": airline,
        "departure_time": departure_time,
        "arrival_time": "14:00",
        "arrival_date": date,
        "arrival_day_label": None,
        "price": price,
        "currency": "USD",
        "stops": 0,
        "segments": [{
            "marketing_carrier_code": airline[:2].upper(),
            "marketing_carrier_name": airline,
            "flight_number": "1",
            "departure_airport": origin,
            "arrival_airport": destination,
            "departure_time_local": f"{date}T{departure_time}:00",
            "arrival_time_local": f"{date}T14:00:00",
            "departure_date": date,
            "departure_time": departure_time,
            "arrival_date": date,
            "arrival_time": "14:00",
            "arrival_day_label": None,
            "connection_after": None,
        }],
        "baggage": None,
        "ignav_id": ignav_id,
    }


class FlightSearchTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.original_database = app.config["DATABASE"]
        self.original_secret_key = app.config["SECRET_KEY"]
        self.original_request_limit = app.config["PROVIDER_REQUEST_LIMIT"]
        app.config["DATABASE"] = os.path.join(self.temp_dir.name, "users.sqlite3")
        app.config["SECRET_KEY"] = "test-secret"
        app.config["PROVIDER_REQUEST_LIMIT"] = 10
        app.config["TESTING"] = True
        init_db()
        self.client = app.test_client()
        with self.client.session_transaction() as user_session:
            user_session["user_email"] = "test@example.com"

    def tearDown(self):
        app.config["DATABASE"] = self.original_database
        app.config["SECRET_KEY"] = self.original_secret_key
        app.config["PROVIDER_REQUEST_LIMIT"] = self.original_request_limit
        app.config["TESTING"] = False
        self.temp_dir.cleanup()

    def test_signed_out_users_cannot_access_provider_endpoints(self):
        client = app.test_client()

        airport_response = client.get("/airport-search?q=Paris")
        search_response = client.get(
            "/search?origin=TAS&destination=IST&date=2027-01-20"
        )
        booking_response = client.post(
            "/booking-links", data={"ignav_id": "selected-itinerary"}
        )

        self.assertEqual(airport_response.status_code, 401)
        self.assertEqual(search_response.status_code, 302)
        self.assertIn("/login?next=", search_response.location)
        self.assertEqual(booking_response.status_code, 302)

    def test_search_page_prompts_signed_out_users_to_log_in(self):
        response = app.test_client().get("/")

        self.assertEqual(response.status_code, 200)
        self.assertIn(b"Log in or sign up before searching flights", response.data)
        self.assertIn(b'class="search-form"', response.data)

    @patch("app.fetch_live_flights")
    @patch("app.fetch_airports", return_value=[])
    def test_provider_budget_is_shared_per_user_across_endpoints(
        self, fetch_airports_mock, fetch_live_mock
    ):
        app.config["PROVIDER_REQUEST_LIMIT"] = 2
        self.client.get("/airport-search?q=Paris")
        self.client.get("/airport-search?q=London")

        blocked = self.client.get(
            "/search?origin=TAS&destination=IST&date=2027-01-20"
        )

        self.assertEqual(blocked.status_code, 429)
        fetch_live_mock.assert_not_called()
        self.assertEqual(fetch_airports_mock.call_count, 2)

        other_client = app.test_client()
        with other_client.session_transaction() as user_session:
            user_session["user_email"] = "other@example.com"
        other_user_response = other_client.get("/airport-search?q=Tokyo")
        self.assertEqual(other_user_response.status_code, 200)

    def test_login_rejects_external_next_url(self):
        self.client.post(
            "/signup",
            data={"email": "user@example.com", "password": "correct horse"},
        )
        self.client.post("/logout")
        response = self.client.post(
            "/login?next=https://example.com",
            data={"email": "user@example.com", "password": "correct horse"},
        )

        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.location, "/")

    def test_search_form_groups_passengers_before_sorting(self):
        response = self.client.get("/")

        self.assertEqual(response.status_code, 200)
        self.assertLess(
            response.data.index(b'class="traveler-box"'),
            response.data.index(b'name="sort_by"'),
        )
        self.assertIn(b'aria-controls="origin-suggestions"', response.data)
        self.assertIn(b'aria-controls="destination-suggestions"', response.data)
        self.assertIn(b'role="listbox"', response.data)
        for name in (
            b"name=\"cabin_class\"",
            b"name=\"adults\"",
            b"name=\"children\"",
            b"name=\"infants_in_seat\"",
            b"name=\"infants_on_lap\"",
        ):
            self.assertIn(name, response.data)

    @patch("app.fetch_airports")
    def test_airport_search_endpoint_returns_provider_matches(self, fetch):
        fetch.return_value = [{
            "code": "CDG",
            "name": "Charles de Gaulle Airport",
            "city": "Paris",
            "country": "FR",
        }]

        response = self.client.get("/airport-search?q=Paris")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json[0]["code"], "CDG")
        fetch.assert_called_once_with("Paris", limit=10)

    @patch("app.fetch_airports")
    def test_country_search_suggests_unique_cities_in_that_country(self, fetch):
        fetch.return_value = [
            {
                "code": "CDG",
                "name": "Charles de Gaulle Airport",
                "city": "Paris",
                "country": "FR",
            },
            {
                "code": "ORY",
                "name": "Orly Airport",
                "city": "Paris",
                "country": "FR",
            },
            {
                "code": "LYS",
                "name": "Lyon Airport",
                "city": "Lyon",
                "country": "FR",
            },
            {
                "code": "JFK",
                "name": "John F. Kennedy International Airport",
                "city": "New York",
                "country": "US",
            },
        ]

        response = self.client.get("/airport-search?q=France")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json, [
            {"kind": "city", "city": "Paris", "country": "France"},
            {"kind": "city", "city": "Lyon", "country": "France"},
        ])
        fetch.assert_called_once_with("France", limit=50)

    def test_airport_lookup_uses_provider_and_caches_results(self):
        cache_key = ("san fran", 5)
        AIRPORT_CACHE.pop(cache_key, None)
        self.addCleanup(AIRPORT_CACHE.pop, cache_key, None)
        response = Mock()
        response.json.return_value = [{
            "code": "SFO",
            "name": "San Francisco International Airport",
            "city": "San Francisco",
            "country": "US",
        }]

        with patch.dict(os.environ, {"IGNAV_API_KEY": "test-key"}):
            with patch("live.requests.get", return_value=response) as get:
                airports = fetch_airports("  San   Fran ", limit=5)

        self.assertEqual(airports[0]["code"], "SFO")
        get.assert_called_once_with(
            "https://ignav.com/api/airports",
            headers={"X-Api-Key": "test-key"},
            params={"q": "San Fran", "limit": 5},
            timeout=10,
        )

    def test_city_names_are_normalized_to_provider_metro_codes(self):
        self.assertEqual(to_airport_code(" New York "), "NYC")
        self.assertEqual(to_airport_code("Toronto"), "YTO")
        self.assertEqual(to_airport_code("Paris"), "PAR")

    @patch("app.fetch_live_flights")
    def test_city_search_keeps_airport_specific_provider_results(self, fetch):
        flight = make_flight(
            "TAS", "CDG", "2027-01-20", "Example Air", 425,
            "paris-itinerary", "10:00"
        )
        flight["search_origin"] = "TAS"
        flight["search_destination"] = "PAR"
        fetch.return_value = [flight]

        response = self.client.get(
            "/search?origin=TAS&destination=Paris&date=2027-01-20"
        )

        self.assertEqual(response.status_code, 200)
        self.assertIn(b"CDG", response.data)
        fetch.assert_called_once_with(
            "TAS",
            "PAR",
            "2027-01-20",
            adults=1,
            children=0,
            infants_in_seat=0,
            infants_on_lap=0,
            cabin_class="economy",
        )

    @patch("app.fetch_live_flights")
    def test_search_passes_cabin_and_passenger_counts_to_fare_service(self, fetch):
        fetch.return_value = []

        response = self.client.get(
            "/search?origin=TAS&destination=IST&date=2027-01-20"
            "&cabin_class=business&adults=2&children=1"
            "&infants_in_seat=1&infants_on_lap=1"
        )

        self.assertEqual(response.status_code, 200)
        fetch.assert_called_once_with(
            "TAS",
            "IST",
            "2027-01-20",
            adults=2,
            children=1,
            infants_in_seat=1,
            infants_on_lap=1,
            cabin_class="business",
        )

    @patch("app.fetch_live_flights")
    def test_invalid_passenger_combinations_are_rejected_before_search(self, fetch):
        invalid_queries = (
            "adults=0",
            "adults=2&children=-1",
            "adults=2&infants_on_lap=3",
            "adults=5&children=5",
            "adults=not-a-number",
            "cabin_class=first",
        )
        for query in invalid_queries:
            with self.subTest(query=query):
                response = self.client.get(
                    "/search?origin=TAS&destination=IST&date=2027-01-20&" + query
                )
                self.assertEqual(response.status_code, 400)
        fetch.assert_not_called()

    def test_live_search_sends_passenger_and_cabin_options(self):
        cache_key = (
            "QAA", "QBB", "2099-02-03", 2, 1, 1, 0, "business"
        )
        CACHE.pop(cache_key, None)
        self.addCleanup(CACHE.pop, cache_key, None)
        response = Mock()
        response.json.return_value = {
            "itineraries": [{
                "price": {"amount": 123, "currency": "USD"},
                "ignav_id": "metro-itinerary",
                "outbound": {
                    "carrier": "Example Air",
                    "segments": [{
                        "departure_airport": "QAA",
                        "arrival_airport": "QBB",
                        "departure_time_local": "2099-02-03T10:00:00",
                        "arrival_time_local": "2099-02-03T14:00:00",
                    }],
                },
            }],
        }

        with patch.dict(os.environ, {"IGNAV_API_KEY": "test-key"}):
            with patch("live.requests.post", return_value=response) as post:
                flights = fetch_live_flights(
                    "QAA",
                    "QBB",
                    "2099-02-03",
                    adults=2,
                    children=1,
                    infants_in_seat=1,
                    infants_on_lap=0,
                    cabin_class="business",
                )

        self.assertEqual(len(flights), 1)
        self.assertEqual(flights[0]["search_origin"], "QAA")
        self.assertEqual(flights[0]["search_destination"], "QBB")
        post.assert_called_once_with(
            "https://ignav.com/api/fares/one-way",
            headers={"X-Api-Key": "test-key"},
            json={
                "origin": "QAA",
                "destination": "QBB",
                "departure_date": "2099-02-03",
                "adults": 2,
                "children": 1,
                "infants_in_seat": 1,
                "infants_on_lap": 0,
                "cabin_class": "business",
            },
            timeout=15,
        )
        CACHE.pop(cache_key, None)

    def test_round_trip_lookup_matches_the_selected_flight_legs(self):
        outbound_segment = {
            "marketing_carrier_code": "AA",
            "flight_number": "101",
            "departure_airport": "TAS",
            "arrival_airport": "LHR",
            "departure_time_local": "2027-01-20T10:00:00",
            "arrival_time_local": "2027-01-20T14:00:00",
        }
        inbound_segment = {
            "marketing_carrier_code": "BA",
            "flight_number": "202",
            "departure_airport": "LHR",
            "arrival_airport": "TAS",
            "departure_time_local": "2027-01-30T15:00:00",
            "arrival_time_local": "2027-01-30T23:00:00",
        }
        response = Mock()
        response.json.return_value = {
            "itineraries": [{
                "ignav_id": "paired-round-trip",
                "outbound": {
                    "carrier": "Example Outbound",
                    "segments": [outbound_segment],
                },
                "inbound": {
                    "carrier": "Example Inbound",
                    "segments": [inbound_segment],
                },
            }],
        }

        with patch.dict(os.environ, {"IGNAV_API_KEY": "test-key"}):
            with patch("live.requests.post", return_value=response) as post:
                ignav_id = find_round_trip_ignav_id(
                    "TAS",
                    "LHR",
                    "2027-01-20",
                    "2027-01-30",
                    flight_segment_signature([outbound_segment]),
                    flight_segment_signature([inbound_segment]),
                    adults=2,
                    children=1,
                    cabin_class="business",
                )

        self.assertEqual(ignav_id, "paired-round-trip")
        post.assert_called_once_with(
            "https://ignav.com/api/fares/round-trip",
            headers={"X-Api-Key": "test-key"},
            json={
                "origin": "TAS",
                "destination": "LHR",
                "departure_date": "2027-01-20",
                "return_date": "2027-01-30",
                "adults": 2,
                "children": 1,
                "infants_in_seat": 0,
                "infants_on_lap": 0,
                "cabin_class": "business",
            },
            timeout=15,
        )

    def test_one_way_conversion_preserves_price_currency_and_booking_id(self):
        itinerary = {
            "price": {"amount": 425.0, "currency": "USD"},
            "ignav_id": "sample-itinerary",
            "outbound": {
                "carrier": "Outbound Air",
                "segments": [{
                    "departure_airport": "TAS",
                    "arrival_airport": "IST",
                    "departure_time_local": "2027-01-20T10:00:00",
                    "arrival_time_local": "2027-01-20T14:00:00",
                }],
            },
        }

        converted = convert_itinerary(itinerary, "TAS", "IST")

        self.assertEqual(converted["price"], 425)
        self.assertEqual(converted["currency"], "USD")
        self.assertEqual(converted["airline"], "Outbound Air")
        self.assertEqual(converted["ignav_id"], "sample-itinerary")
        self.assertEqual(converted["search_origin"], "TAS")
        self.assertEqual(converted["search_destination"], "IST")
        self.assertIsNone(converted["duration"])

    def test_duplicate_filter_keeps_distinct_flight_numbers(self):
        first = make_flight(
            "IST", "TAS", "2027-01-30", "Return Airline", 140,
            "flight-one", "12:00"
        )
        second = make_flight(
            "IST", "TAS", "2027-01-30", "Return Airline", 140,
            "flight-two", "12:00"
        )
        second["segments"][0]["flight_number"] = "2"

        results = remove_duplicates([first, second])

        self.assertEqual(len(results), 2)

    def test_conversion_shows_next_day_airport_change_and_baggage(self):
        itinerary = {
            "price": {"amount": 425.0, "currency": "USD"},
            "ignav_id": "sample-itinerary",
            "bags": {"carry_on": 1, "checked": 1},
            "outbound": {
                "carrier": "Example Air",
                "segments": [
                    {
                        "marketing_carrier_name": "Example Air",
                        "flight_number": "101",
                        "departure_airport": "TAS",
                        "arrival_airport": "LAX",
                        "departure_time_local": "2027-01-20T20:00:00",
                        "arrival_time_local": "2027-01-20T22:30:00",
                        "departure_time_utc": "2027-01-21T01:00:00Z",
                        "arrival_time_utc": "2027-01-21T02:00:00Z",
                    },
                    {
                        "marketing_carrier_name": "Example Air",
                        "flight_number": "202",
                        "departure_airport": "SFO",
                        "arrival_airport": "JFK",
                        "departure_time_local": "2027-01-21T08:30:00",
                        "arrival_time_local": "2027-01-22T01:00:00",
                        "departure_time_utc": "2027-01-21T07:30:00Z",
                        "arrival_time_utc": "2027-01-22T06:00:00Z",
                    },
                ],
            },
        }

        converted = convert_itinerary(itinerary)

        first_segment = converted["segments"][0]
        second_segment = converted["segments"][1]
        self.assertEqual(first_segment["connection_after"]["layover"], "5h 30m")
        self.assertTrue(first_segment["connection_after"]["airport_change"])
        self.assertEqual(first_segment["connection_after"]["arrival_airport"], "LAX")
        self.assertEqual(first_segment["connection_after"]["departure_airport"], "SFO")
        self.assertEqual(second_segment["arrival_day_label"], "next day")
        self.assertEqual(second_segment["arrival_time"], "01:00")
        self.assertEqual(converted["duration"], "1 day 5h")
        self.assertEqual(converted["baggage"], {"carry_on": 1, "checked": 1})

    @patch("app.fetch_live_flights")
    def test_results_show_transfers_next_day_arrival_and_baggage(self, fetch):
        itinerary = {
            "price": {"amount": 425.0, "currency": "USD"},
            "ignav_id": "sample-itinerary",
            "bags": {"carry_on": 1, "checked": 1},
            "outbound": {
                "carrier": "Example Air",
                "segments": [
                    {
                        "marketing_carrier_name": "Example Air",
                        "flight_number": "101",
                        "departure_airport": "TAS",
                        "arrival_airport": "LAX",
                        "departure_time_local": "2027-01-20T20:00:00",
                        "arrival_time_local": "2027-01-20T22:30:00",
                        "departure_time_utc": "2027-01-21T01:00:00Z",
                        "arrival_time_utc": "2027-01-21T02:00:00Z",
                    },
                    {
                        "marketing_carrier_name": "Example Air",
                        "flight_number": "202",
                        "departure_airport": "SFO",
                        "arrival_airport": "JFK",
                        "departure_time_local": "2027-01-21T08:30:00",
                        "arrival_time_local": "2027-01-22T01:00:00",
                        "departure_time_utc": "2027-01-21T07:30:00Z",
                        "arrival_time_utc": "2027-01-22T06:00:00Z",
                    },
                ],
            },
        }
        fetch.return_value = [convert_itinerary(itinerary)]

        response = self.client.get(
            "/search?origin=TAS&destination=JFK&date=2027-01-20"
        )

        self.assertEqual(response.status_code, 200)
        self.assertIn(b"Departure", response.data)
        self.assertIn(b"1 stop", response.data)
        self.assertIn(b"Airport change: LAX", response.data)
        self.assertIn(b"SFO", response.data)
        self.assertIn(b"Layover: 5h 30m", response.data)
        self.assertIn(b"2027-01-22 01:00 (next day)", response.data)
        self.assertIn(b"1 day 5h", response.data)
        self.assertIn(b'class="flight-overview"', response.data)
        self.assertIn(b'<details class="flight-details">', response.data)
        self.assertIn(b"Carry-on: 1", response.data)
        self.assertNotIn(b"+1", response.data)
        self.assertNotIn(b"Outbound", response.data)

    @patch("app.fetch_live_flights")
    def test_round_trip_results_offer_alternate_returns_and_combined_prices(self, fetch):
        fetch.side_effect = [
            [
                make_flight(
                    "TAS", "IST", "2027-01-20", "Outbound Air", 250,
                    "departure-a", "10:00"
                ),
            ],
            [
                make_flight(
                    "IST", "TAS", "2027-01-30", "Return Air A", 140,
                    "return-a", "12:00"
                ),
                make_flight(
                    "IST", "TAS", "2027-01-30", "Return Air B", 190,
                    "return-b", "13:00"
                ),
            ],
        ]

        response = self.client.get(
            "/search?origin=TAS&destination=IST&date=2027-01-20"
            "&return_date=2027-01-30&cabin_class=business"
            "&adults=2&children=1"
        )

        self.assertEqual(response.status_code, 200)
        self.assertIn(b"Return Air A", response.data)
        self.assertIn(b"Return Air B", response.data)
        self.assertIn(b"USD 390", response.data)
        self.assertIn(b'value="return-b"', response.data)
        self.assertNotIn(b"<th>Return</th>", response.data)
        self.assertEqual(fetch.call_args_list, [
            call(
                "TAS",
                "IST",
                "2027-01-20",
                adults=2,
                children=1,
                infants_in_seat=0,
                infants_on_lap=0,
                cabin_class="business",
            ),
            call(
                "IST",
                "TAS",
                "2027-01-30",
                adults=2,
                children=1,
                infants_in_seat=0,
                infants_on_lap=0,
                cabin_class="business",
            ),
        ])

    @patch("app.fetch_live_flights")
    def test_sorting_by_time_keeps_all_return_choices_available(self, fetch):
        fetch.side_effect = [
            [make_flight(
                "TAS", "IST", "2027-01-20", "Outbound Air", 250,
                "departure-a", "10:00"
            )],
            [
                make_flight(
                    "IST", "TAS", "2027-01-30", "Later Return", 140,
                    "return-later", "13:00"
                ),
                make_flight(
                    "IST", "TAS", "2027-01-30", "Earlier Return", 190,
                    "return-earlier", "11:00"
                ),
            ],
        ]

        response = self.client.get(
            "/search?origin=TAS&destination=IST&date=2027-01-20"
            "&return_date=2027-01-30&sort_by=departure_time"
        )

        self.assertEqual(response.status_code, 200)
        earlier_index = response.data.index(b'value="return-earlier"')
        later_index = response.data.index(b'value="return-later"')
        self.assertLess(earlier_index, later_index)
        self.assertIn(b"Later Return", response.data)

    def test_booking_url_adds_https_to_provider_domain(self):
        self.assertEqual(
            normalize_booking_url("airline.example/book/flight"),
            "https://airline.example/book/flight",
        )

    def test_booking_url_rejects_non_https_protocols(self):
        with self.assertRaises(RuntimeError):
            normalize_booking_url("javascript:alert(1)")

    @patch("app.fetch_booking_links")
    def test_booking_options_link_to_the_provider(self, fetch):
        fetch.return_value = {
            "booking_options": [{
                "legs": ["outbound", "inbound"],
                "links": [{
                    "provider_name": "Example Airline",
                    "specificity": "exact_flight",
                    "url": "https://airline.example/book",
                }],
            }],
        }

        response = self.client.post(
            "/booking-links",
            data={"ignav_id": "selected-itinerary"},
        )

        self.assertEqual(response.status_code, 200)
        self.assertIn(b'href="https://airline.example/book"', response.data)
        self.assertIn(b"Book departure + return", response.data)
        fetch.assert_called_once_with("selected-itinerary")

    @patch("app.fetch_booking_links")
    def test_round_trip_booking_links_are_requested_for_both_selected_legs(self, fetch):
        fetch.side_effect = [
            {"booking_options": [{
                "legs": ["outbound"],
                "links": [{
                    "provider_name": "Departure Airline",
                    "url": "https://departure.example/book",
                }],
            }]},
            {"booking_options": [{
                "legs": ["outbound"],
                "links": [{
                    "provider_name": "Return Airline",
                    "url": "https://return.example/book",
                }],
            }]},
        ]

        response = self.client.post(
            "/booking-links",
            data={
                "departure_ignav_id": "departure-id",
                "return_ignav_id": "return-id",
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertIn(b"Book Departure", response.data)
        self.assertIn(b"Book Return", response.data)
        self.assertIn(b"Some booking options require separate purchases", response.data)
        self.assertEqual(fetch.call_args_list, [
            call("departure-id"),
            call("return-id"),
        ])

    @patch("app.find_round_trip_ignav_id", return_value="paired-round-trip")
    @patch("app.fetch_booking_links")
    def test_round_trip_booking_uses_one_combined_link_when_available(
        self, fetch, find_round_trip
    ):
        fetch.return_value = {"booking_options": [{
            "legs": ["outbound", "inbound"],
            "links": [{
                "provider_name": "Example Airline",
                "url": "https://airline.example/round-trip",
            }],
        }]}
        departure_signature = [[
            "AA", "101", "TAS", "LHR",
            "2027-01-20T10:00:00", "2027-01-20T14:00:00",
        ]]
        return_signature = [[
            "BA", "202", "LHR", "TAS",
            "2027-01-30T15:00:00", "2027-01-30T23:00:00",
        ]]

        response = self.client.post(
            "/booking-links",
            data={
                "departure_ignav_id": "departure-id",
                "return_ignav_id": "return-id",
                "departure_signature": json.dumps(departure_signature),
                "return_signature": json.dumps(return_signature),
                "origin": "TAS",
                "destination": "LHR",
                "departure_date": "2027-01-20",
                "return_date": "2027-01-30",
                "adults": "2",
                "children": "1",
                "infants_in_seat": "0",
                "infants_on_lap": "0",
                "cabin_class": "business",
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertIn(b'href="https://airline.example/round-trip"', response.data)
        self.assertIn(b"Book departure + return", response.data)
        self.assertNotIn(b"separate one-way trips", response.data)
        fetch.assert_called_once_with("paired-round-trip")
        find_round_trip.assert_called_once_with(
            origin="TAS",
            destination="LHR",
            departure_date="2027-01-20",
            return_date="2027-01-30",
            departure_signature=departure_signature,
            return_signature=return_signature,
            adults=2,
            children=1,
            infants_in_seat=0,
            infants_on_lap=0,
            cabin_class="business",
        )

    @patch("app.find_round_trip_ignav_id", return_value=None)
    @patch("app.fetch_booking_links")
    def test_round_trip_booking_falls_back_when_provider_has_no_matching_pair(
        self, fetch, find_round_trip
    ):
        fetch.side_effect = [
            {"booking_options": [{
                "legs": ["outbound"],
                "links": [{
                    "provider_name": "Departure Airline",
                    "url": "https://departure.example/book",
                }],
            }]},
            {"booking_options": [{
                "legs": ["outbound"],
                "links": [{
                    "provider_name": "Return Airline",
                    "url": "https://return.example/book",
                }],
            }]},
        ]
        departure_signature = [[
            "AA", "101", "TAS", "LHR",
            "2027-01-20T10:00:00", "2027-01-20T14:00:00",
        ]]
        return_signature = [[
            "BA", "202", "LHR", "TAS",
            "2027-01-30T15:00:00", "2027-01-30T23:00:00",
        ]]

        response = self.client.post(
            "/booking-links",
            data={
                "departure_ignav_id": "departure-id",
                "return_ignav_id": "return-id",
                "departure_signature": json.dumps(departure_signature),
                "return_signature": json.dumps(return_signature),
                "origin": "TAS",
                "destination": "LHR",
                "departure_date": "2027-01-20",
                "return_date": "2027-01-30",
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertIn(b"not available as a combined round trip", response.data)
        self.assertIn(b"separate purchases", response.data)
        self.assertEqual(fetch.call_args_list, [
            call("departure-id"),
            call("return-id"),
        ])
        find_round_trip.assert_called_once()


if __name__ == "__main__":
    unittest.main()
