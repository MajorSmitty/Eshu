"""Today's forecast for the morning briefing, from Open-Meteo (CC BY 4.0, free for non-commercial use).

Nothing is sent anywhere until a city is entered in Settings.
"""
import logging
import httpx

GEOCODE = "https://geocoding-api.open-meteo.com/v1/search"
FORECAST = "https://api.open-meteo.com/v1/forecast"
STATES = dict(pair.split(":") for pair in (
    "al:alabama,ak:alaska,az:arizona,ar:arkansas,ca:california,co:colorado,ct:connecticut,de:delaware,fl:florida,"
    "ga:georgia,hi:hawaii,id:idaho,il:illinois,in:indiana,ia:iowa,ks:kansas,ky:kentucky,la:louisiana,me:maine,"
    "md:maryland,ma:massachusetts,mi:michigan,mn:minnesota,ms:mississippi,mo:missouri,mt:montana,ne:nebraska,"
    "nv:nevada,nh:new hampshire,nj:new jersey,nm:new mexico,ny:new york,nc:north carolina,nd:north dakota,"
    "oh:ohio,ok:oklahoma,or:oregon,pa:pennsylvania,ri:rhode island,sc:south carolina,sd:south dakota,"
    "tn:tennessee,tx:texas,ut:utah,vt:vermont,va:virginia,wa:washington,wv:west virginia,wi:wisconsin,"
    "wy:wyoming,dc:district of columbia").split(","))
SKY = {0: "clear", 1: "mostly clear", 2: "partly cloudy", 3: "cloudy", 45: "foggy", 48: "freezing fog",
       51: "light drizzle", 53: "drizzle", 55: "heavy drizzle", 56: "freezing drizzle", 57: "freezing drizzle",
       61: "light rain", 63: "rain", 65: "heavy rain", 66: "freezing rain", 67: "freezing rain",
       71: "light snow", 73: "snow", 75: "heavy snow", 77: "snow grains", 80: "light showers", 81: "showers",
       82: "heavy showers", 85: "snow showers", 86: "heavy snow showers", 95: "thunderstorms",
       96: "thunderstorms with hail", 99: "thunderstorms with hail"}


def _get(url: str, params: dict) -> dict:
    response = httpx.get(url, params=params, timeout=10, headers={"User-Agent": "Eshu"})
    response.raise_for_status()
    return response.json()


def find(city: str) -> dict | None:
    """'Austin' or 'Austin, TX' as a place, or None when there is no match."""
    name, *rest = [part.strip() for part in city.split(",")]
    if not name:
        return None
    found = _get(GEOCODE, {"name": name, "count": 20, "language": "en", "format": "json"}).get("results") or []
    for word in (part.lower() for part in rest if part):
        wanted = {word, STATES.get(word, word)}
        found = [p for p in found if wanted & {str(p.get(k, "")).lower() for k in ("admin1", "country", "country_code")}]
    if not found:
        return None
    place = found[0]
    label = ", ".join(str(v) for v in (place.get("name"), place.get("admin1") or place.get("country")) if v)
    return {"label": label, "latitude": place["latitude"], "longitude": place["longitude"],
            "fahrenheit": place.get("country_code") in ("US", "LR", "MM")}


def today(city: str) -> dict:
    """The forecast, or {'error': why} so the rest of the briefing still goes out."""
    try:
        place = find(city)
        if not place:
            return {"error": f"Couldn't find “{city}”. Try City, State in Settings → Discord."}
        daily = _get(FORECAST, {
            "latitude": place["latitude"], "longitude": place["longitude"], "timezone": "auto", "forecast_days": 1,
            "daily": "weather_code,temperature_2m_max,temperature_2m_min,precipitation_probability_max",
            "temperature_unit": "fahrenheit" if place["fahrenheit"] else "celsius"})["daily"]
        rain = daily["precipitation_probability_max"][0]
        return {"place": place["label"], "sky": SKY.get(daily["weather_code"][0], "mixed"),
                "high": round(daily["temperature_2m_max"][0]), "low": round(daily["temperature_2m_min"][0]),
                "rain": None if rain is None else round(rain), "unit": "F" if place["fahrenheit"] else "C"}
    except (httpx.HTTPError, KeyError, IndexError, TypeError, ValueError):
        logging.exception("Weather lookup failed")
        return {"error": "Weather is unavailable right now."}
