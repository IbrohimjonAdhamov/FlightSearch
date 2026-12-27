import os
import unittest
from unittest.mock import Mock, call, patch

from app import app
from live import (
    CACHE,
    convert_itinerary,
    fetch_live_flights,
    normalize_booking_url,
    remove_duplicates,
)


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
        app.config["TESTING"] = True
        self.client = app.test_client()

    def tearDown(self):
        app.config["TESTING"] = False

    def test_search_form_groups_passengers_before_sorting(self):
        response = self.client.get("/")

        self.assertEqual(response.status_code, 200)
        self.assertLess(
            response.data.index(b'class="traveler-box"'),
            response.data.index(b'name="sort_by"'),
        )
        for name in (
            b"name=\"cabin_class\"",
            b"name=\"adults\"",
            b"name=\"children\"",
            b"name=\"infants_in_seat\"",
            b"name=\"infants_on_lap\"",
        ):
            self.assertIn(name, response.data)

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
        response.json.return_value = {"itineraries": []}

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

        self.assertEqual(flights, [])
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

        converted = convert_itinerary(itinerary)

        self.assertEqual(converted["price"], 425)
        self.assertEqual(converted["currency"], "USD")
        self.assertEqual(converted["airline"], "Outbound Air")
        self.assertEqual(converted["ignav_id"], "sample-itinerary")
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
        self.assertIn(b"separate one-way trips", response.data)
        self.assertEqual(fetch.call_args_list, [
            call("departure-id"),
            call("return-id"),
        ])


if __name__ == "__main__":
    unittest.main()
