#!/usr/bin/env python3
"""
EverUpkeep — Weekly Autonomous AI SEO Agent (24/7 Illinois)
Runs automatically every Monday via GitHub Actions (.github/workflows/weekly-seo-update.yml):
1. Fetches live 7-day Illinois weather (Naperville, Schaumburg & Aurora) via Open-Meteo API.
2. Generates a fresh, weather-matched local appliance care guide using:
   - OpenRouter Free API (OPENROUTER_API_KEY — also auto-detects sk-or- keys in GEMINI_API_KEY)
     with automatic free-model fallback rotation (`openrouter/free` + free backup models),
   - Google Gemini API (GEMINI_API_KEY) if configured,
   - Safe offline weather-matched fallback if no API key is configured or rate-limited.
3. Strictly sanitizes output: ZERO fixed dollar rates ($), ZERO email addresses, ZERO form tags.
4. Safely updates the AUTO_SEO_ARTICLE_START..END block across all 17 HTML pages,
   refreshes <meta name="article:modified_time">, and updates sitemap.xml <lastmod> dates.
"""
from __future__ import annotations

import datetime as dt
import html
import os
import re
from pathlib import Path
from typing import Dict, List, Optional

import requests

IL_LAT = 41.7508
IL_LON = -88.1535
DISPATCH_PHONE = "+1 (448) 288-6525"
SITE_URL = "https://everappliance.com"
START_MARKER = "<!-- AUTO_SEO_ARTICLE_START -->"
END_MARKER = "<!-- AUTO_SEO_ARTICLE_END -->"

OPENROUTER_ENDPOINT = "https://openrouter.ai/api/v1/chat/completions"
OPENROUTER_FREE_MODELS: List[str] = [
    "openrouter/free",
    "google/gemini-2.0-flash-exp:free",
    "meta-llama/llama-3.3-70b-instruct:free",
    "mistralai/mistral-small-3.1-24b-instruct:free",
    "qwen/qwen-2.5-72b-instruct:free",
]


def fetch_illinois_weather() -> Dict[str, float]:
    url = (
        "https://api.open-meteo.com/v1/forecast"
        f"?latitude={IL_LAT}&longitude={IL_LON}"
        "&current=temperature_2m,precipitation"
        "&daily=temperature_2m_max,temperature_2m_min"
        "&temperature_unit=fahrenheit&precipitation_unit=inch"
        "&timezone=America%2FChicago&forecast_days=7"
    )
    r = requests.get(url, timeout=20)
    r.raise_for_status()
    data = r.json()
    cur = data.get("current", {})
    daily = data.get("daily", {})
    return {
        "temp_f": round(float(cur.get("temperature_2m", 32.0)), 1),
        "low_f": round(float(min(daily.get("temperature_2m_min") or [24.0])), 1),
        "high_f": round(float(max(daily.get("temperature_2m_max") or [42.0])), 1),
    }


def sanitize_text(text: str) -> str:
    # Strictly forbid fixed dollar signs/rates, emails, and HTML form tags
    cleaned = re.sub(r"\$\s*\d[\d,.\s-]*", "upfront flat-rate assessment", text)
    cleaned = cleaned.replace("$", "")
    cleaned = re.sub(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}", DISPATCH_PHONE, cleaned)
    cleaned = re.sub(r"<[^>]+>", "", cleaned)
    # Escape backticks so JS template literals inside HTML stay 100% valid
    cleaned = cleaned.replace("`", "'")
    return " ".join(cleaned.split()).strip()


def call_openrouter(api_key: str, prompt: str) -> Optional[str]:
    custom_model = os.getenv("OPENROUTER_MODEL", "").strip()
    models = ([custom_model] if custom_model else []) + [
        m for m in OPENROUTER_FREE_MODELS if m != custom_model
    ]
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
        "HTTP-Referer": SITE_URL,
        "X-Title": "EverUpkeep Weekly SEO Agent",
    }
    for model in models:
        try:
            resp = requests.post(
                OPENROUTER_ENDPOINT,
                headers=headers,
                json={
                    "model": model,
                    "messages": [{"role": "user", "content": prompt}],
                    "temperature": 0.6,
                    "max_tokens": 180,
                },
                timeout=30,
            )
            if resp.status_code != 200:
                continue
            choices = resp.json().get("choices") or []
            if not choices:
                continue
            content = (choices[0].get("message") or {}).get("content", "")
            cleaned = sanitize_text(content)
            if cleaned:
                print(f"Generated SEO summary via OpenRouter ({model})")
                return cleaned
        except Exception:
            continue
    return None


def call_gemini(api_key: str, prompt: str) -> Optional[str]:
    try:
        endpoint = (
            "https://generativelanguage.googleapis.com/v1beta/models/"
            f"gemini-2.0-flash:generateContent?key={api_key}"
        )
        resp = requests.post(
            endpoint,
            json={"contents": [{"parts": [{"text": prompt}]}]},
            timeout=25,
        )
        resp.raise_for_status()
        candidates = resp.json().get("candidates", [])
        text = candidates[0]["content"]["parts"][0]["text"]
        cleaned = sanitize_text(text)
        if cleaned:
            print("Generated SEO summary via Google Gemini")
            return cleaned
    except Exception:
        return None
    return None


def generate_ai_summary(weather: Dict[str, float]) -> str:
    openrouter_key = os.getenv("OPENROUTER_API_KEY", "").strip()
    gemini_key = os.getenv("GEMINI_API_KEY", "").strip()

    # Auto-detect OpenRouter key even if pasted into GEMINI_API_KEY secret
    if not openrouter_key and gemini_key.startswith("sk-or-"):
        openrouter_key = gemini_key
        gemini_key = ""

    fallback = (
        f"With Illinois temperatures ranging from {weather['low_f']}F to {weather['high_f']}F this week, "
        f"homeowners in Naperville, Schaumburg, and Aurora should inspect refrigerator door gaskets, "
        f"clear dryer exhaust vents, and check washer inlet hoses. EverUpkeep provides 24/7 "
        f"certified appliance repair backed by our 90-Day Parts & Labor Warranty—call {DISPATCH_PHONE}."
    )

    prompt = (
        f"Write a concise 2-sentence local SEO seasonal appliance care tip for homeowners in "
        f"Naperville, Schaumburg, and Aurora, Illinois based on this week's weather "
        f"(current {weather['temp_f']}F, low {weather['low_f']}F, high {weather['high_f']}F). "
        f"Mention EverUpkeep, 24/7 service, 90-Day Warranty, and phone {DISPATCH_PHONE}. "
        f"STRICT RULES: No dollar signs, no prices, no email addresses, no HTML tags."
    )

    if openrouter_key:
        result = call_openrouter(openrouter_key, prompt)
        if result:
            return result

    if gemini_key:
        result = call_gemini(gemini_key, prompt)
        if result:
            return result

    print("Using safe offline weather-matched SEO fallback")
    return sanitize_text(fallback)


def main() -> None:
    root = Path(__file__).resolve().parent.parent
    weather = fetch_illinois_weather()
    summary = html.escape(generate_ai_summary(weather))
    today = dt.date.today().isoformat()

    article_block = (
        f"{START_MARKER}\n"
        f"              <article class=\"hover-card bg-white rounded-3xl p-6 sm:p-8 border border-sky-200 shadow-sm\">\n"
        f"                <span class=\"text-xs font-extrabold uppercase tracking-wider text-[#0284C7]\">Updated {today} • 24/7 Live Illinois Appliance Care</span>\n"
        f"                <h3 class=\"text-xl font-black text-[#003B5C] mt-1\">Illinois {weather['low_f']}°F–{weather['high_f']}°F Weekly Appliance Readiness (Naperville, Schaumburg &amp; Aurora)</h3>\n"
        f"                <p class=\"text-sm text-slate-600 mt-2 leading-relaxed\">{summary}</p>\n"
        f"              </article>\n"
        f"              {END_MARKER}"
    )

    pattern = re.compile(re.escape(START_MARKER) + r"[\s\S]*?" + re.escape(END_MARKER))
    updated_pages = 0
    for html_file in sorted(root.glob("*.html")):
        txt = html_file.read_text(encoding="utf-8")
        if START_MARKER in txt and END_MARKER in txt:
            txt = pattern.sub(article_block, txt)
            txt = re.sub(
                r'<meta name="article:modified_time" content="[^"]*" />',
                f'<meta name="article:modified_time" content="{today}" />',
                txt,
                count=1,
            )
            html_file.write_text(txt, encoding="utf-8")
            updated_pages += 1

    sm = root / "sitemap.xml"
    if sm.exists():
        sm.write_text(
            re.sub(r"<lastmod>[^<]+</lastmod>", f"<lastmod>{today}</lastmod>", sm.read_text(encoding="utf-8")),
            encoding="utf-8",
        )

    print(f"SEO Automation Complete: updated {updated_pages} HTML pages & sitemap.xml for {today} (IL {weather['temp_f']}F)")


if __name__ == "__main__":
    main()
