from flask import Flask, request, render_template
from search import flights, search_flights, to_airport_code, is_valid_date

app = Flask(__name__)

@app.route("/")
def hello():
    return render_template("index.html")


@app.route("/search")
def find_flight():
    origin = request.args.get("origin", "")
    destination = request.args.get("destination", "")
    origin = to_airport_code(origin)
    destination = to_airport_code(destination)
    date = request.args.get("date", "")
    sort_by = request.args.get("sort_by", "price")
    return_date = request.args.get("return_date", "")

    if not is_valid_date(date):
        return render_template("results.html", results=[], error="Invalid departure date."), 400
    if return_date and not is_valid_date(return_date):
        return render_template("results.html", results=[], error="Invalid return date."), 400
    if return_date and return_date < date:
        return render_template("results.html", results=[], error="Return date is before departure date."), 400

    return_results = []
    try:
        results = search_flights(flights, origin, destination, date, sorting_by=sort_by)
        if return_date:
            return_results = search_flights(flights, destination, origin, return_date, sorting_by=sort_by)
    except ValueError:
        return render_template("results.html", results=[], error="Invalid sort option."), 400
    return render_template("results.html", results=results, return_results=return_results)

if __name__ == "__main__":
    app.run(debug=True)