from search import flights, search_flights, is_valid_date
from live import fetch_live_flights

flights = fetch_live_flights("TAS", "ICN", "2027-01-15")
print(len(flights))
print(flights[:3])



