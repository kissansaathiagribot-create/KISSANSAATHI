import os
import re
import json
import base64
import logging
from pathlib import Path
from datetime import datetime, timezone

import httpx
import uvicorn

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from pydantic import BaseModel


# ============================================================
# OPENROUTER CONFIGURATION
# ============================================================

# Paste your NEW OpenRouter API key here on your computer.
# Never publish this key in frontend JavaScript.
OPENROUTER_API_KEY = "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"

API_KEY = (
    os.getenv("OPENROUTER_API_KEY")
    or OPENROUTER_API_KEY
)

OPENROUTER_MODEL = "openrouter/free"

OPENROUTER_URL = (
    "https://openrouter.ai/api/v1/chat/completions"
)

BASE_DIR = Path(__file__).resolve().parent
INDEX_FILE = BASE_DIR / "index.html"

REQUEST_TIMEOUT = 150.0

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("kisan-saathi")


# ============================================================
# FASTAPI APPLICATION
# ============================================================

app = FastAPI(
    title="Kisan Saathi",
    description="AI Agricultural Assistant using OpenRouter",
    version="3.0"
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"]
)


# ============================================================
# REQUEST MODELS
# ============================================================

class DiagnoseRequest(BaseModel):
    image: str
    lang: str = "English"
    place: str = "India"


class ChatRequest(BaseModel):
    message: str
    lang: str = "English"
    place: str = "India"


# ============================================================
# OPENROUTER API FUNCTION
# ============================================================

async def ask_openrouter(messages, temperature=0.3):

    if (
        not API_KEY
        or API_KEY == "PASTE_YOUR_OPENROUTER_API_KEY_HERE"
    ):
        raise HTTPException(
            status_code=500,
            detail="OpenRouter API key is missing in server.py."
        )

    headers = {
        "Authorization": f"Bearer {API_KEY}",
        "Content-Type": "application/json",
        "X-Title": "Kisan Saathi"
    }

    payload = {
        "model": OPENROUTER_MODEL,
        "messages": messages,
        "temperature": temperature,
        "max_tokens": 1500,
        "stream": False
    }

    try:

        async with httpx.AsyncClient(
            timeout=httpx.Timeout(REQUEST_TIMEOUT)
        ) as client:

            response = await client.post(
                OPENROUTER_URL,
                headers=headers,
                json=payload
            )

        if response.status_code >= 400:

            try:
                error_data = response.json()
                error_message = (
                    error_data.get("error", {}).get(
                        "message",
                        response.text[:1000]
                    )
                )
            except Exception:
                error_message = response.text[:1000]

            logger.error(
                "OpenRouter error %s: %s",
                response.status_code,
                error_message
            )

            if response.status_code in (401, 402, 403, 429):
                raise HTTPException(
                    status_code=response.status_code,
                    detail=f"OpenRouter error: {error_message}"
                )

            raise HTTPException(
                status_code=502,
                detail=(
                    "OpenRouter could not complete the request: "
                    f"{error_message}"
                )
            )

        data = response.json()
        choices = data.get("choices", [])

        if not choices:
            logger.error(
                "OpenRouter returned no choices: %s",
                data
            )

            raise HTTPException(
                status_code=502,
                detail="No AI response was returned. Please try again."
            )

        message = choices[0].get("message", {})
        answer = message.get("content", "")

        if isinstance(answer, list):
            answer = "".join(
                part.get("text", "")
                for part in answer
                if isinstance(part, dict)
            )

        if not isinstance(answer, str) or not answer.strip():

            raise HTTPException(
                status_code=502,
                detail="The AI returned an empty response."
            )

        actual_model = data.get(
            "model",
            OPENROUTER_MODEL
        )

        logger.info(
            "OpenRouter response successful. Model: %s",
            actual_model
        )

        return answer, actual_model

    except HTTPException:
        raise

    except httpx.TimeoutException:

        logger.exception("OpenRouter request timed out")

        raise HTTPException(
            status_code=504,
            detail="AI request timed out. Please try again."
        )

    except httpx.RequestError:

        logger.exception("OpenRouter connection error")

        raise HTTPException(
            status_code=502,
            detail="Could not connect to OpenRouter. Check your internet."
        )

    except Exception:

        logger.exception("Unexpected OpenRouter error")

        raise HTTPException(
            status_code=500,
            detail="Unexpected AI server error."
        )


# ============================================================
# JSON EXTRACTION
# ============================================================

def extract_json(text):

    cleaned = text.strip()

    cleaned = re.sub(
        r"^```(?:json)?\s*",
        "",
        cleaned,
        flags=re.IGNORECASE
    )

    cleaned = re.sub(
        r"\s*```$",
        "",
        cleaned
    )

    try:

        result = json.loads(cleaned)

        if isinstance(result, dict):
            return result

    except json.JSONDecodeError:
        pass

    match = re.search(
        r"\{.*\}",
        cleaned,
        flags=re.DOTALL
    )

    if match:

        try:

            result = json.loads(match.group(0))

            if isinstance(result, dict):
                return result

        except json.JSONDecodeError:
            pass

    logger.error(
        "Could not extract JSON: %s",
        cleaned[:1000]
    )

    raise HTTPException(
        status_code=502,
        detail="AI returned an invalid diagnosis. Please try again."
    )


# ============================================================
# IMAGE PROCESSING
# ============================================================

def process_image(image_data):

    if not image_data:

        raise HTTPException(
            status_code=400,
            detail="No image was provided."
        )

    mime_type = "image/jpeg"

    if image_data.startswith("data:"):

        match = re.match(
            r"^data:(image/(?:jpeg|png|webp));base64,(.*)$",
            image_data,
            flags=re.DOTALL
        )

        if not match:

            raise HTTPException(
                status_code=400,
                detail="Unsupported image. Use JPEG, PNG or WEBP."
            )

        mime_type = match.group(1)
        image_data = match.group(2)

    try:

        image_bytes = base64.b64decode(
            image_data,
            validate=True
        )

    except Exception:

        raise HTTPException(
            status_code=400,
            detail="Invalid image data."
        )

    if not image_bytes:

        raise HTTPException(
            status_code=400,
            detail="Uploaded image is empty."
        )

    if len(image_bytes) > 8 * 1024 * 1024:

        raise HTTPException(
            status_code=413,
            detail="Image is too large. Maximum size is 8 MB."
        )

    encoded_image = base64.b64encode(
        image_bytes
    ).decode("utf-8")

    return mime_type, encoded_image


# ============================================================
# REAL MAHARASHTRA MANDI PRICES
# India API - Agmarknet daily data
# ============================================================

MANDI_API_URL = "https://api.dharun.dev/v1/mandi"


@app.get("/api/mandi-prices")
async def get_mandi_prices(
    commodity: str = None,
    district: str = None,
    market: str = None,
    date: str = None,
    limit: int = 100
):

    """
    Returns actual Agmarknet mandi records for Maharashtra.
    No sample values or estimated prices are generated.
    """

    if limit < 1 or limit > 1000:

        raise HTTPException(
            status_code=400,
            detail="Limit must be between 1 and 1000."
        )

    params = {
        "state": "Maharashtra",
        "limit": limit
    }

    for name, value in (
        ("commodity", commodity),
        ("district", district),
        ("market", market),
        ("date", date)
    ):

        if value and value.strip():
            params[name] = value.strip()

    try:

        async with httpx.AsyncClient(timeout=25.0) as client:

            response = await client.get(
                MANDI_API_URL,
                params=params
            )

        if response.status_code >= 400:

            logger.error(
                "Mandi provider error %s: %s",
                response.status_code,
                response.text[:500]
            )

            raise HTTPException(
                status_code=502,
                detail="Mandi price provider returned an error."
            )

        payload = response.json()

    except HTTPException:
        raise

    except httpx.TimeoutException:

        raise HTTPException(
            status_code=504,
            detail="Mandi price provider timed out."
        )

    except httpx.RequestError:

        logger.exception(
            "Mandi provider connection failed"
        )

        raise HTTPException(
            status_code=502,
            detail="Could not connect to the mandi price provider."
        )

    except ValueError:

        raise HTTPException(
            status_code=502,
            detail="Mandi provider returned invalid JSON."
        )

    records = payload.get("data", [])
    meta = payload.get("meta", {})

    if not isinstance(records, list):

        raise HTTPException(
            status_code=502,
            detail="Mandi provider returned an unexpected data format."
        )

    clean_records = []

    for item in records:

        if not isinstance(item, dict):
            continue

        clean_records.append({

            "state": item.get("state"),
            "district": item.get("district"),
            "market": item.get("market"),
            "commodity": item.get("commodity"),
            "variety": item.get("variety"),
            "grade": item.get("grade"),
            "arrival_date": item.get("arrival_date"),
            "min_price": item.get("min_price"),
            "max_price": item.get("max_price"),
            "modal_price": item.get("modal_price"),
            "fetched_at": item.get("fetched_at")

        })

    return {

        "success": True,

        "source": "India API / Agmarknet",

        "state": "Maharashtra",

        "retrieved_at": datetime.now(
            timezone.utc
        ).isoformat(),

        "count": len(clean_records),

        "meta": meta,

        "records": clean_records

    }


# ============================================================
# WEBSITE
# ============================================================

@app.get("/")
async def home():

    if not INDEX_FILE.exists():

        return {
            "application": "Kisan Saathi",
            "status": "running",
            "message": "index.html was not found."
        }

    return FileResponse(INDEX_FILE)


# ============================================================
# HEALTH CHECK
# ============================================================

@app.get("/health")
async def health():

    return {

        "status": "running",

        "application": "Kisan Saathi",

        "ai_provider": "OpenRouter",

        "model": OPENROUTER_MODEL

    }


# ============================================================
# AI STATUS
# ============================================================

@app.get("/api/status")
async def api_status():

    configured = (
        bool(API_KEY)
        and API_KEY != "PASTE_YOUR_OPENROUTER_API_KEY_HERE"
    )

    return {

        "server": "online",

        "ai_provider": "OpenRouter",

        "model": OPENROUTER_MODEL,

        "api_key_configured": configured,

        "image_analysis": True,

        "chatbot": True

    }


# ============================================================
# PLANT IMAGE DIAGNOSIS
# ============================================================

@app.post("/diagnose")
async def diagnose(request: DiagnoseRequest):

    logger.info(
        "Plant diagnosis requested. Location: %s",
        request.place
    )

    mime_type, image_base64 = process_image(
        request.image
    )

    prompt = f"""
You are Kisan Saathi, an agricultural image analysis assistant.

Analyze the uploaded plant photograph.

Location: {request.place}
Language: {request.lang}

Identify visible plant symptoms carefully.

Return ONLY a valid JSON object with these exact fields:

{{
    "pest": "Likely pest, disease, nutrient issue or unknown",
    "confidence": "Low, Medium or High",
    "severity": "Low, Moderate, High or Unclear",
    "signs": "Visible symptoms observed in the image",
    "part": "Affected plant part or unknown",
    "product": "Recommend consulting a local KVK or agricultural officer for suitable approved treatment",
    "ai": "Short explanation of the image analysis",
    "mix": "Safe non-chemical management suggestions",
    "zone": "Relevant general agricultural advice for the location"
}}

IMPORTANT:

1. Do not invent symptoms.
2. Do not claim certainty when the image is unclear.
3. Do not claim an AI diagnosis is scientifically confirmed.
4. Give safe, practical, non-chemical suggestions.
5. Do not provide pesticide recipes, chemical mixing instructions
   or chemical application dosages.
6. Recommend confirmation by a local agricultural expert.
7. Write all values in the requested language.
8. Return JSON only, without Markdown code fences.
"""

    messages = [

        {
            "role": "user",

            "content": [

                {
                    "type": "text",
                    "text": prompt
                },

                {
                    "type": "image_url",

                    "image_url": {
                        "url": (
                            f"data:{mime_type};base64,"
                            f"{image_base64}"
                        )
                    }
                }

            ]
        }

    ]

    answer, actual_model = await ask_openrouter(
        messages,
        temperature=0.2
    )

    result = extract_json(answer)

    expected_fields = [

        "pest",
        "confidence",
        "severity",
        "signs",
        "part",
        "product",
        "ai",
        "mix",
        "zone"

    ]

    for field in expected_fields:

        result.setdefault(
            field,
            "Information unavailable"
        )

    logger.info(
        "Diagnosis completed using %s",
        actual_model
    )

    return result


# ============================================================
# FARMING CHATBOT
# ============================================================

@app.post("/api/chat")
async def chat(request: ChatRequest):

    if not request.message.strip():

        raise HTTPException(
            status_code=400,
            detail="Please enter a question."
        )

    prompt = f"""
You are Kisan Saathi, an intelligent farming assistant.

Location: {request.place}
Required language: {request.lang}

Answer the farmer's question in simple, practical language.

Question:
{request.message}

GUIDELINES:

- Focus on crops, soil, irrigation, weather and agriculture.
- Use simple explanations.
- Do not invent current crop prices or weather readings.
- Do not invent government schemes.
- For uncertain plant diseases, recommend a local agricultural expert.
- Do not provide dangerous chemical recipes or pesticide dosages.
- Give clear and useful answers.
- Respond in the requested language.
"""

    messages = [

        {
            "role": "user",
            "content": prompt
        }

    ]

    answer, actual_model = await ask_openrouter(
        messages,
        temperature=0.5
    )

    return {

        "answer": answer,

        "response": answer,

        "ai": "OpenRouter",

        "model": actual_model

    }


# ============================================================
# START SERVER
# ============================================================

if __name__ == "__main__":

    logger.info(
        "Starting Kisan Saathi with OpenRouter"
    )

    logger.info(
        "Model router: %s",
        OPENROUTER_MODEL
    )

    uvicorn.run(

        app,

        host="127.0.0.1",

        port=8000,

        reload=False

    )