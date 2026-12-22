import os
import time
import requests
from dotenv import load_dotenv

MAX_AGE = 300
CACHE = {}

load_dotenv()

def convert_itinerary(itinerary):
    segments = itinerary["outbound"]["segments"]
    first = segments[0]
    last = segments[-1]
    departure_datetime = first["departure_time_local"]
    arrival_datetime = last["arrival_time_local"]
    arrival_time = arrival_datetime[11:16]
    if departure_datetime[:10] != arrival_datetime[:10]:
        arrival_time += "+1"

    price = itinerary["price"]["amount"]
    if price == int(price):
        price = int(price)

    return {
        "origin": first["departure_airport"],
        "destination": last["arrival_airport"],
        "date": departure_datetime[:10],
        "airline": itinerary["outbound"]["carrier"],
        "departure_time": departure_datetime[11:16],
        "arrival_time": arrival_time,
        "price": price,
        "stops": len(segments) - 1,
    }


def remove_duplicates(flights):
    seen = {}
    for flight in flights:
        key = (
            flight["airline"],
            flight["departure_time"],
            flight["arrival_time"],
            flight["stops"],
            flight["price"],
        )
        if key not in seen:
            seen[key] = flight
    return list(seen.values())


def fetch_live_flights(origin, destination, date):
    cache_key = (origin, destination, date)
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
        },
        timeout=15,
    )
    response.raise_for_status()
    data = response.json()
    flights = remove_duplicates(
        [convert_itinerary(itinerary) for itinerary in data.get("itineraries", [])]
    )
    CACHE[cache_key] = {"data": flights, "time": time.time()}
    return flights