import smtplib
import ssl
import html
import logging
import smtplib
from email.message import EmailMessage

import httpx
import uvicorn
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, EmailStr


# ==================================================
# GMAIL CONFIGURATION
# ==================================================

GMAIL_ADDRESS = "kissansaathiagribot@gmail.com"
GMAIL_APP_PASSWORD = "prdefttgmzrbrslo"


# ==================================================
# SERVER CONFIGURATION
# ==================================================

app = FastAPI(title="Kisan Saathi Gmail Weather Service")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("kisan-gmail")


# ==================================================
# REQUEST MODEL
# ==================================================

class WeatherEmailRequest(BaseModel):
    recipient_email: EmailStr
    place: str = "Pune"
    place: str = "Satara"
    place: str = "Baramati"
    place: str = "Junnar"
    place: str = "Indapur"
# ==================================================
# WEATHER DESCRIPTION
# ==================================================

def weather_description(code):
    descriptions = {
        0: "Clear sky",
        1: "Mainly clear",
        2: "Partly cloudy",
        3: "Overcast",
        45: "Fog",
        48: "Depositing rime fog",
        51: "Light drizzle",
        53: "Moderate drizzle",
        55: "Dense drizzle",
        61: "Slight rain",
        63: "Moderate rain",
        65: "Heavy rain",
        71: "Slight snowfall",
        73: "Moderate snowfall",
        75: "Heavy snowfall",
        80: "Rain showers",
        81: "Moderate rain showers",
        82: "Heavy rain showers",
        95: "Thunderstorm",
        96: "Thunderstorm with hail",
        99: "Heavy thunderstorm with hail"
    }

    return descriptions.get(code, "Weather conditions unavailable")


# ==================================================
# LOCATION CLEANING
# ==================================================

def clean_location(place):
    place = place.strip()

    # Remove common labels added by the website
    place = place.replace("(Haveli)", "")
    place = place.replace("(Pune)", "")
    place = place.replace("(Satara)","")
    place = place.replace("(My field)","")
    return place.strip()


# ==================================================
# GET WEATHER DATA
# ==================================================

async def get_weather(place):

    place = clean_location(place)

    if not place:
        raise HTTPException(
            status_code=400,
            detail="Please provide a location."
        )

    search_names = [place]

    # Try city name if the location contains extra details
    if "(" in place:
        search_names.append(place.split("(")[0].strip())

    if "," in place:
        search_names.append(place.split(",")[0].strip())

    location = None

    async with httpx.AsyncClient(timeout=25) as client:

        # Find location
        for search_name in dict.fromkeys(search_names):

            if not search_name:
                continue

            try:
                geo_response = await client.get(
                    "https://geocoding-api.open-meteo.com/v1/search",
                    params={
                        "name": search_name,
                        "count": 5,
                        "language": "en",
                        "format": "json"
                    }
                )

                geo_response.raise_for_status()

                results = geo_response.json().get("results", [])

                if results:
                    # Prefer an Indian result when available
                    location = next(
                        (
                            item for item in results
                            if item.get("country_code") == "IN"
                        ),
                        results[0]
                    )
                    break

            except httpx.HTTPError:
                logger.exception("Geocoding request failed")
                raise HTTPException(
                    status_code=502,
                    detail="Weather location service is unavailable."
                )

        if not location:
            raise HTTPException(
                status_code=404,
                detail=f"Location not found: {place}. Try entering just Pune."
            )

        latitude = location["latitude"]
        longitude = location["longitude"]

        location_name = location.get("name", place)
        country = location.get("country", "")

        # Get current weather and 3-day forecast
        try:
            weather_response = await client.get(
                "https://api.open-meteo.com/v1/forecast",
                params={
                    "latitude": latitude,
                    "longitude": longitude,
                    "current": (
                        "temperature_2m,"
                        "relative_humidity_2m,"
                        "precipitation,"
                        "weather_code,"
                        "wind_speed_10m"
                    ),
                    "daily": (
                        "temperature_2m_max,"
                        "temperature_2m_min,"
                        "precipitation_probability_max,"
                        "precipitation_sum"
                    ),
                    "forecast_days": 3,
                    "timezone": "auto"
                }
            )

            weather_response.raise_for_status()
            weather_data = weather_response.json()

        except httpx.HTTPError:
            logger.exception("Weather API request failed")
            raise HTTPException(
                status_code=502,
                detail="Could not retrieve weather information."
            )

    return location_name, country, weather_data


# ==================================================
# SEND GMAIL
# ==================================================
def send_email(recipient, subject, body):

    if (
        not GMAIL_ADDRESS
        or not GMAIL_APP_PASSWORD
        or GMAIL_ADDRESS == "yourgmail@gmail.com"
        or GMAIL_APP_PASSWORD == "your-app-password"
    ):
        raise HTTPException(
            status_code=500,
            detail="Please configure your Gmail address and App Password."
        )

    message = EmailMessage()

    message["Subject"] = subject
    message["From"] = GMAIL_ADDRESS
    message["To"] = recipient

    message.set_content(
        "Your Kisan Saathi weather report is available in HTML format."
    )

    message.add_alternative(body, subtype="html")

    try:
        with smtplib.SMTP(
            "smtp.gmail.com",
            587,
            timeout=30
        ) as smtp:

            smtp.ehlo()

            smtp.starttls(
                context=ssl.create_default_context()
            )

            smtp.ehlo()

            smtp.login(
                GMAIL_ADDRESS,
                GMAIL_APP_PASSWORD.replace(" ", "")
            )

            smtp.send_message(message)

        logger.info("Weather email sent to %s", recipient)

    except smtplib.SMTPAuthenticationError:
        logger.exception("Gmail authentication failed")

        raise HTTPException(
            status_code=401,
            detail="Gmail login failed. Check your Gmail address and App Password."
        )

    except Exception:
        logger.exception("Email sending failed")

        raise HTTPException(
            status_code=500,
            detail="Email sending failed. Check your internet connection and Gmail settings."
        )
        


# ==================================================
# HOME ROUTE
# ==================================================

@app.get("/")
def home():
    return {
        "project": "Kisan Saathi",
        "service": "Gmail Weather Report",
        "status": "online"
    }


# ==================================================
# HEALTH CHECK
# ==================================================

@app.get("/health")
def health():
    return {
        "status": "online",
        "gmail_configured": bool(
            GMAIL_ADDRESS
            and GMAIL_APP_PASSWORD
            and GMAIL_ADDRESS != "kissansaathiagribot@gmail.com"
            and GMAIL_APP_PASSWORD != "prdefttgmzrbrslo"
        )
    }


# ==================================================
# SEND WEATHER REPORT ROUTE
# ==================================================

@app.post("/send-weather")
async def send_weather(request: WeatherEmailRequest):

    place = request.place.strip()

    if not place:
        raise HTTPException(
            status_code=400,
            detail="Please enter a location."
        )

    # Fetch weather
    location_name, country, data = await get_weather(place)

    current = data.get("current", {})
    daily = data.get("daily", {})

    temperature = current.get("temperature_2m", "N/A")
    humidity = current.get("relative_humidity_2m", "N/A")
    rainfall = current.get("precipitation", "N/A")
    wind = current.get("wind_speed_10m", "N/A")

    condition = weather_description(
        current.get("weather_code")
    )

    # Build forecast table
    forecast_rows = ""

    dates = daily.get("time", [])

    for index, date in enumerate(dates):

        minimum = daily["temperature_2m_min"][index]
        maximum = daily["temperature_2m_max"][index]
        rain_chance = daily["precipitation_probability_max"][index]
        rain_amount = daily["precipitation_sum"][index]

        forecast_rows += f"""
        <tr>
            <td>{html.escape(str(date))}</td>
            <td>{minimum} °C</td>
            <td>{maximum} °C</td>
            <td>{rain_chance}%</td>
            <td>{rain_amount} mm</td>
        </tr>
        """

    safe_location = html.escape(location_name)
    safe_country = html.escape(country)

    # HTML email
    email_html = f"""
    <!DOCTYPE html>
    <html>
    <body style="
        font-family:Arial,sans-serif;
        background:#f1f7ef;
        padding:20px;
    ">

    <div style="
        max-width:700px;
        margin:auto;
        background:white;
        padding:25px;
        border-radius:14px;
    ">

        <h1 style="color:#287a36;">
            🌱 Kisan Saathi
        </h1>

        <h2>Farm Weather Report</h2>

        <p>
            <b>Location:</b>
            {safe_location}, {safe_country}
        </p>

        <hr>

        <h3>🌤 Current Weather</h3>

        <table cellpadding="10" style="width:100%;">

            <tr>
                <td><b>Temperature</b></td>
                <td>{temperature} °C</td>
            </tr>

            <tr>
                <td><b>Condition</b></td>
                <td>{html.escape(condition)}</td>
            </tr>

            <tr>
                <td><b>Humidity</b></td>
                <td>{humidity}%</td>
            </tr>

            <tr>
                <td><b>Rainfall</b></td>
                <td>{rainfall} mm</td>
            </tr>

            <tr>
                <td><b>Wind Speed</b></td>
                <td>{wind} km/h</td>
            </tr>

        </table>

        <hr>

        <h3>📅 3-Day Weather Forecast</h3>

        <table
            border="1"
            cellpadding="9"
            cellspacing="0"
            style="
                width:100%;
                border-collapse:collapse;
                text-align:center;
            "
        >

            <tr style="background:#dff0dc;">
                <th>Date</th>
                <th>Min</th>
                <th>Max</th>
                <th>Rain Chance</th>
                <th>Rainfall</th>
            </tr>

            {forecast_rows}

        </table>

        <p style="
            margin-top:25px;
            color:#666;
            font-size:13px;
        ">
            Generated by Kisan Saathi.
            Weather forecasts are estimates and may change.
        </p>

    </div>

    </body>
    </html>
    """

    # Send email
    send_email(
        str(request.recipient_email),
        f"Kisan Saathi Weather Report - {location_name}",
        email_html
    )

    return {
        "success": True,
        "message": "Weather report sent successfully!",
        "recipient": str(request.recipient_email),
        "location": location_name
    }


# ==================================================
# START SERVER
# ==================================================

if __name__ == "__main__":

    print("Starting Kisan Saathi Gmail Server...")

    uvicorn.run(
        app,
        host="127.0.0.1",
        port=8001
    )
