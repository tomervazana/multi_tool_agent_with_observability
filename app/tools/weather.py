import httpx

NAME = "weather"
DESCRIPTION = (
    "Fetch current weather (temperature in Celsius, wind speed, conditions) "
    "for a city. Uses Open-Meteo. Geocodes the city name first."
)
SCHEMA = {
    "type": "object",
    "properties": {
        "city": {
            "type": "string",
            "description": "City name, e.g. 'Tel Aviv', 'Berlin', 'New York'.",
        },
    },
    "required": ["city"],
}

WEATHER_CODE = {
    0: "clear sky", 1: "mainly clear", 2: "partly cloudy", 3: "overcast",
    45: "fog", 48: "depositing rime fog",
    51: "light drizzle", 53: "drizzle", 55: "heavy drizzle",
    61: "light rain", 63: "rain", 65: "heavy rain",
    71: "light snow", 73: "snow", 75: "heavy snow",
    80: "rain showers", 81: "heavy rain showers", 82: "violent rain showers",
    95: "thunderstorm", 96: "thunderstorm with hail", 99: "severe thunderstorm",
}


def run(city: str) -> dict:
    with httpx.Client(timeout=10.0) as client:
        geo = client.get(
            "https://geocoding-api.open-meteo.com/v1/search",
            params={"name": city, "count": 1, "language": "en", "format": "json"},
        ).json()
        if not geo.get("results"):
            raise ValueError(f"weather: city '{city}' not found")
        place = geo["results"][0]
        lat, lon = place["latitude"], place["longitude"]
        resolved = f"{place['name']}, {place.get('country', '')}".strip(", ")

        wx = client.get(
            "https://api.open-meteo.com/v1/forecast",
            params={"latitude": lat, "longitude": lon, "current_weather": True},
        ).json()
        cur = wx["current_weather"]
        return {
            "city": resolved,
            "temperature_c": cur["temperature"],
            "wind_kmh": cur["windspeed"],
            "conditions": WEATHER_CODE.get(cur["weathercode"], "unknown"),
            "observed_at": cur["time"],
        }
