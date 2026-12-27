from datetime import datetime
import json

VALID_SORT_FIELDS = ["price", "departure_time", "arrival_time"]

with open("flights.json", encoding="utf-8") as f:
    flights = json.load(f)


def is_valid_date(text):
    try:
        datetime.strptime(text, "%Y-%m-%d")
        return True
    except ValueError:
        return False

        

CITY_TO_CODE = {
    "tashkent": "TAS",
    "istanbul": "IST",
    "seoul": "ICN",
    "new york": "NYC",
    "new york city": "NYC",
    "toronto": "YTO",
    "paris": "PAR",
}

def to_airport_code(text):
    cleaned_text = " ".join(text.casefold().split())
    code = CITY_TO_CODE.get(cleaned_text)
    if code:
        return code
    return cleaned_text.upper()




def search_flights(flights, origin, destination, date, sorting_by = "price"):
    if sorting_by not in VALID_SORT_FIELDS:
        raise ValueError(f"sorting_by must be one of {VALID_SORT_FIELDS}, got '{sorting_by}'")
    results = []
    for flight in flights:
        flight_origin = flight.get("search_origin", flight["origin"])
        flight_destination = flight.get("search_destination", flight["destination"])
        if (
            origin == flight_origin
            and destination == flight_destination
            and date == flight["date"]
        ):
            results.append(flight)

    sorted_list = sorted(results, key=lambda flight: flight[sorting_by])
           
    return sorted_list
