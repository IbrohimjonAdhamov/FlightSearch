from datetime import datetime


flight1 = {
    "origin": "TAS",
    "destination": "IST",
    "date": "2026-12-25",
    "airline": "Uzbekistan Airways",
    "departure_time": "09:05",
    "arrival_time": "14:30",
    "price": 250
}

flight2 = {
    "origin": "TAS",
    "destination": "ICN",
    "date": "2026-12-25",
    "airline": "Turkish Airlines",
    "departure_time": "10:10",
    "arrival_time": "15:30",
    "price": 300
}

flight3 = {
    "origin": "TAS",
    "destination": "IST",
    "date": "2026-12-26",
    "airline": "Air China",
    "departure_time": "16:10",
    "arrival_time": "22:30",
    "price": 350
}

flight4 = {
    "origin": "TAS",
    "destination": "IST",
    "date": "2026-12-25",
    "airline": "American Airlines",
    "departure_time": "14:10",
    "arrival_time": "17:30",
    "price": 170
}

flight5 = {
    "origin": "IST",
    "destination": "TAS",
    "date": "2026-12-30",
    "airline": "Turkish Airlines",
    "departure_time": "08:20",
    "arrival_time": "15:45",
    "price": 280
}

flight6 = {
    "origin": "IST",
    "destination": "TAS",
    "date": "2026-12-30",
    "airline": "Uzbekistan Airways",
    "departure_time": "13:40",
    "arrival_time": "20:55",
    "price": 220
}

flight7 = {
    "origin": "IST",
    "destination": "TAS",
    "date": "2026-12-31",
    "airline": "Pegasus",
    "departure_time": "22:10",
    "arrival_time": "05:30",
    "price": 195
}

def is_valid_date(text):
    try:
        datetime.strptime(text, "%Y-%m-%d")
        return True
    except ValueError:
        return False

        



flights = [flight1, flight2, flight3, flight4, flight5, flight6, flight7]

CITY_TO_CODE = {
    "tashkent": "TAS",
    "istanbul": "IST",
    "seoul": "ICN"
}

def to_airport_code(text):
    cleaned_text = text.strip().lower()
    code = CITY_TO_CODE.get(cleaned_text)
    if code:
        return code
    return cleaned_text.upper()




def search_flights(flights, origin, destination, date, sorting_by = "price"):
    valid_fields = ["price", "departure_time", "arrival_time"]
    if sorting_by not in valid_fields:
        raise ValueError(f"sorting_by must be one of {valid_fields}, got '{sorting_by}'")
    results = []
    for flight in flights:
        if origin == flight["origin"] and destination == flight["destination"] and date == flight["date"]:
            results.append(flight)

    sorted_list = sorted(results, key=lambda flight: flight[sorting_by])
           
    return sorted_list
