import os
import time
from datetime import date, datetime, timezone
from urllib.parse import urlparse, urlunparse

import requests
from dotenv import load_dotenv

MAX_AGE = 300
CACHE = {}
AIRPORT_CACHE = {}

load_dotenv()

def convert_itinerary(itinerary, requested_origin=None, requested_destination=None):
    leg = convert_leg(itinerary["outbound"])
    price = itinerary["price"]["amount"]
    return {
        "origin": leg["segments"][0]["departure_airport"],
        "destination": leg["segments"][-1]["arrival_airport"],
        "search_origin": (
            requested_origin or leg["segments"][0]["departure_airport"]
        ),
        "search_destination": (
            requested_destination or leg["segments"][-1]["arrival_airport"]
        ),
        "segment_signature": flight_segment_signature(leg["segments"]),
        "date": leg["departure_date"],
        "departure_date": leg["departure_date"],
        "airline": leg["airline"],
        "departure_time": leg["departure_time"],
        "arrival_time": leg["arrival_time"],
        "arrival_date": leg["arrival_date"],
        "arrival_day_label": leg["arrival_day_label"],
        "duration": leg["duration"],
        "price": int(price) if price == int(price) else price,
        "currency": itinerary["price"]["currency"],
        "stops": leg["stops"],
        "segments": leg["segments"],
        "baggage": convert_baggage(itinerary),
        "ignav_id": itinerary["ignav_id"],
    }


def arrival_day_label(departure_date, arrival_date):
    day_difference = (
        date.fromisoformat(arrival_date) - date.fromisoformat(departure_date)
    ).days
    if day_difference == 1:
        return "next day"
    if day_difference > 1:
        return f"{day_difference} days later"
    return None


def format_duration(minutes):
    days, remaining_minutes = divmod(minutes, 24 * 60)
    hours, minutes = divmod(remaining_minutes, 60)
    parts = []
    if days:
        parts.append(f"{days} day" + ("s" if days != 1 else ""))
    if hours:
        parts.append(f"{hours}h")
    if minutes:
        parts.append(f"{minutes}m")
    return " ".join(parts) or "0m"


def flight_segment_signature(segments):
    return [
        [
            str(
                segment.get("marketing_carrier_code")
                or segment.get("operating_carrier_code")
                or ""
            ),
            str(segment.get("flight_number") or ""),
            segment["departure_airport"],
            segment["arrival_airport"],
            segment["departure_time_local"],
            segment["arrival_time_local"],
        ]
        for segment in segments
    ]


def convert_leg(leg):
    source_segments = leg["segments"]
    if not source_segments:
        raise RuntimeError("Flight service returned a leg without flight segments")

    segments = []
    for index, source_segment in enumerate(source_segments):
        departure_datetime = source_segment["departure_time_local"]
        arrival_datetime = source_segment["arrival_time_local"]
        segment = dict(source_segment)
        segment.update({
            "departure_date": departure_datetime[:10],
            "departure_time": departure_datetime[11:16],
            "arrival_date": arrival_datetime[:10],
            "arrival_time": arrival_datetime[11:16],
            "arrival_day_label": arrival_day_label(
                departure_datetime[:10], arrival_datetime[:10]
            ),
            "connection_after": None,
        })

        if index + 1 < len(source_segments):
            next_segment = source_segments[index + 1]
            layover = calculate_layover(
                source_segment.get("arrival_time_utc"),
                next_segment.get("departure_time_utc"),
            )
            arrival_airport = source_segment["arrival_airport"]
            departure_airport = next_segment["departure_airport"]
            segment["connection_after"] = {
                "arrival_airport": arrival_airport,
                "departure_airport": departure_airport,
                "airport_change": arrival_airport != departure_airport,
                "layover": layover,
            }
        segments.append(segment)

    first = segments[0]
    last = segments[-1]
    return {
        "airline": leg["carrier"],
        "departure_date": first["departure_date"],
        "departure_time": first["departure_time"],
        "arrival_date": last["arrival_date"],
        "arrival_time": last["arrival_time"],
        "arrival_day_label": arrival_day_label(
            first["departure_date"], last["arrival_date"]
        ),
        "duration": calculate_flight_duration(segments),
        "stops": len(segments) - 1,
        "segments": segments,
    }


def calculate_flight_duration(segments):
    departure_time_utc = segments[0].get("departure_time_utc")
    arrival_time_utc = segments[-1].get("arrival_time_utc")
    if not departure_time_utc or not arrival_time_utc:
        return None

    departure = parse_utc_datetime(departure_time_utc)
    arrival = parse_utc_datetime(arrival_time_utc)
    minutes = int((arrival - departure).total_seconds() // 60)
    if minutes < 0:
        raise RuntimeError("Flight service returned an invalid flight duration")
    return format_duration(minutes)


def parse_utc_datetime(value):
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as error:
        raise RuntimeError("Flight service returned invalid UTC segment times") from error

    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def calculate_layover(arrival_time_utc, departure_time_utc):
    if not arrival_time_utc or not departure_time_utc:
        return None
    arrival = parse_utc_datetime(arrival_time_utc)
    departure = parse_utc_datetime(departure_time_utc)

    minutes = int((departure - arrival).total_seconds() // 60)
    if minutes < 0:
        raise RuntimeError("Flight service returned an invalid connection time")
    return format_duration(minutes)


def convert_baggage(itinerary):
    bags = itinerary.get("bags")
    if not isinstance(bags, dict):
        return None
    return {
        "carry_on": bags.get("carry_on"),
        "checked": bags.get("checked"),
    }


def fetch_airports(query, limit=10):
    query = " ".join(query.split())
    if len(query) < 2:
        return []

    cache_key = (query.casefold(), limit)
    entry = AIRPORT_CACHE.get(cache_key)
    if entry and time.time() - entry["time"] < MAX_AGE:
        return entry["data"]

    api_key = os.getenv("IGNAV_API_KEY")
    if not api_key:
        raise RuntimeError("IGNAV_API_KEY is not set")

    response = requests.get(
        "https://ignav.com/api/airports",
        headers={"X-Api-Key": api_key},
        params={"q": query, "limit": limit},
        timeout=10,
    )
    response.raise_for_status()
    data = response.json()
    if not isinstance(data, list):
        raise RuntimeError("Flight service returned invalid airport-search data")

    airports = []
    for airport in data:
        if not isinstance(airport, dict) or any(
            not isinstance(airport.get(field), str)
            for field in ("code", "name", "city", "country")
        ):
            raise RuntimeError("Flight service returned invalid airport-search data")
        airports.append({
            "code": airport["code"].strip().upper(),
            "name": airport["name"].strip(),
            "city": airport["city"].strip(),
            "country": airport["country"].strip(),
        })

    AIRPORT_CACHE[cache_key] = {"data": airports, "time": time.time()}
    return airports


def remove_duplicates(flights):
    seen = {}
    for flight in flights:
        key = (
            tuple(
                (
                    segment.get("marketing_carrier_code"),
                    segment.get("flight_number"),
                    segment["departure_airport"],
                    segment["arrival_airport"],
                    segment["departure_time_local"],
                    segment["arrival_time_local"],
                )
                for segment in flight["segments"]
            ),
            flight["price"],
            flight["currency"],
        )
        if key not in seen:
            seen[key] = flight
    return list(seen.values())


def fetch_live_flights(
    origin,
    destination,
    date,
    adults=1,
    children=0,
    infants_in_seat=0,
    infants_on_lap=0,
    cabin_class="economy",
):
    cache_key = (
        origin,
        destination,
        date,
        adults,
        children,
        infants_in_seat,
        infants_on_lap,
        cabin_class,
    )
    entry = CACHE.get(cache_key)
    if entry and time.time() - entry["time"] < MAX_AGE:
        return entry["data"]

    api_key = os.getenv("IGNAV_API_KEY")
    if not api_key:
        raise RuntimeError("IGNAV_API_KEY is not set")

    response = requests.post(
        "https://ignav.com/api/fares/one-way",
        headers={"X-Api-Key": api_key},
        json={
            "origin": origin,
            "destination": destination,
            "departure_date": date,
            "adults": adults,
            "children": children,
            "infants_in_seat": infants_in_seat,
            "infants_on_lap": infants_on_lap,
            "cabin_class": cabin_class,
        },
        timeout=15,
    )
    response.raise_for_status()
    data = response.json()
    flights = remove_duplicates(
        [
            convert_itinerary(itinerary, origin, destination)
            for itinerary in data.get("itineraries", [])
        ]
    )
    CACHE[cache_key] = {"data": flights, "time": time.time()}
    return flights


def find_round_trip_ignav_id(
    origin,
    destination,
    departure_date,
    return_date,
    departure_signature,
    return_signature,
    adults=1,
    children=0,
    infants_in_seat=0,
    infants_on_lap=0,
    cabin_class="economy",
):
    api_key = os.getenv("IGNAV_API_KEY")
    if not api_key:
        raise RuntimeError("IGNAV_API_KEY is not set")

    response = requests.post(
        "https://ignav.com/api/fares/round-trip",
        headers={"X-Api-Key": api_key},
        json={
            "origin": origin,
            "destination": destination,
            "departure_date": departure_date,
            "return_date": return_date,
            "adults": adults,
            "children": children,
            "infants_in_seat": infants_in_seat,
            "infants_on_lap": infants_on_lap,
            "cabin_class": cabin_class,
        },
        timeout=15,
    )
    response.raise_for_status()
    data = response.json()
    if not isinstance(data, dict) or not isinstance(data.get("itineraries"), list):
        raise RuntimeError("Flight service returned invalid round-trip data")

    for itinerary in data["itineraries"]:
        if (
            not isinstance(itinerary, dict)
            or not isinstance(itinerary.get("outbound"), dict)
            or not isinstance(itinerary.get("inbound"), dict)
        ):
            raise RuntimeError("Flight service returned invalid round-trip data")

        outbound = convert_leg(itinerary["outbound"])
        inbound = convert_leg(itinerary["inbound"])
        if (
            flight_segment_signature(outbound["segments"]) == departure_signature
            and flight_segment_signature(inbound["segments"]) == return_signature
        ):
            ignav_id = itinerary.get("ignav_id")
            if not isinstance(ignav_id, str) or not ignav_id:
                raise RuntimeError("Flight service returned an invalid itinerary ID")
            return ignav_id

    return None


def fetch_booking_links(ignav_id):
    api_key = os.getenv("IGNAV_API_KEY")
    if not api_key:
        raise RuntimeError("IGNAV_API_KEY is not set")

    response = requests.post(
        "https://ignav.com/api/fares/booking-links",
        headers={"X-Api-Key": api_key},
        json={"ignav_id": ignav_id},
        timeout=15,
    )
    if response.status_code == 404:
        return {"booking_options": [], "observed_at": None}
    response.raise_for_status()
    data = response.json()
    if not isinstance(data, dict) or not isinstance(data.get("booking_options"), list):
        raise RuntimeError("Flight service returned invalid booking-link data")
    for option in data["booking_options"]:
        if (
            not isinstance(option, dict)
            or not isinstance(option.get("legs"), list)
            or not isinstance(option.get("links"), list)
        ):
            raise RuntimeError("Flight service returned invalid booking-link data")
        for link in option.get("links", []):
            if not isinstance(link, dict) or "url" not in link:
                raise RuntimeError("Flight service returned invalid booking-link data")
            link["url"] = normalize_booking_url(link["url"])
    return data


def normalize_booking_url(url):
    if not isinstance(url, str) or not url.strip():
        raise RuntimeError("Flight service returned an invalid booking URL")

    url = url.strip()
    if not url.lower().startswith(("https://", "http://")):
        url = "https:" + url if url.startswith("//") else "https://" + url.lstrip("/")
    parsed = urlparse(url)
    try:
        parsed.port
    except ValueError as error:
        raise RuntimeError("Flight service returned an invalid booking URL") from error
    if (
        parsed.scheme != "https"
        or not parsed.hostname
        or parsed.username
        or parsed.password
    ):
        raise RuntimeError("Flight service returned an invalid booking URL")
    return urlunparse(parsed)