import json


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


with open("sample_response.json", encoding="utf-8") as f:
    data = json.load(f)

for itinerary in data["itineraries"]:
    print(convert_itinerary(itinerary))