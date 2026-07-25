from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from dotenv import load_dotenv
from groq import Groq
import mysql.connector
import os
import json

load_dotenv()

app = FastAPI()

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

client = Groq(api_key=os.getenv("GROQ_API_KEY"))


def get_db_connection():
    return mysql.connector.connect(
        host="localhost",
        user="root",
        password="",   # replace with your real password
        database="foodchows"
    )


def fetch_items_from_db():
    conn = get_db_connection()
    cursor = conn.cursor(dictionary=True)
    cursor.execute("SELECT * FROM food_items")
    items = cursor.fetchall()
    cursor.close()
    conn.close()
    return items


def ensure_translations_table(cursor):
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS item_translations (
            id INT AUTO_INCREMENT PRIMARY KEY,
            item_name VARCHAR(255) NOT NULL,
            language VARCHAR(50) NOT NULL,
            translated_name VARCHAR(255) NOT NULL,
            updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
            UNIQUE KEY unique_item_lang (item_name, language)
        )
    """)


def translate_item_core(item_name: str, target_language: str):
    prompt = f"""
    Translate the food item name "{item_name}" into {target_language}.

    Respond ONLY with valid JSON, no extra text, no markdown formatting:
    {{
        "original": "{item_name}",
        "language": "{target_language}",
        "translated": "the translated name here"
    }}
    """

    completion = client.chat.completions.create(
        model="llama-3.3-70b-versatile",
        messages=[{"role": "user", "content": prompt}],
        max_tokens=800   # ✅ changed from 200 → 800 to prevent truncation
    )

    raw_text = completion.choices[0].message.content
    raw_text = raw_text.replace("```json", "").replace("```", "").strip()

    try:
        return json.loads(raw_text)
    except:
        return {"error": "Could not parse translation", "raw": raw_text}


# =========================================================
# Original JSON API (unchanged)
# =========================================================

@app.get("/")
def home_api_fallback():
    return {"message": "FoodChow Translation Feature is running"}


@app.get("/items")
def get_items():
    return fetch_items_from_db()


class TranslateRequest(BaseModel):
    item_name: str
    target_languages: list[str]    # ✅ now a list

@app.post("/translate")
def translate_item(request: TranslateRequest):
    results = {}
    for language in request.target_languages:
        results[language] = translate_item_core(request.item_name, language)
    return {
        "item_name": request.item_name,
        "translations": results
    }


class SaveAllRequest(BaseModel):
    item_name: str
    translations: dict[str, str]

@app.post("/save-all")
def save_all(request: SaveAllRequest):

    conn = get_db_connection()
    cursor = conn.cursor()

    ensure_translations_table(cursor)

    for language, translated_name in request.translations.items():

        cursor.execute(
            """
            INSERT INTO item_translations
            (item_name, language, translated_name)
            VALUES (%s, %s, %s)
            ON DUPLICATE KEY UPDATE
            translated_name = VALUES(translated_name)
            """,
            (
                request.item_name,
                language,
                translated_name
            )
        )

    conn.commit()

    cursor.close()
    conn.close()

    return {
        "success": True,
        "message": "All translations saved successfully."
    }