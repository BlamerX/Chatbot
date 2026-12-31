"""Cloudflare Workers AI image generation with a bounded daily allowance."""
import base64
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import sqlite3
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from backend.llm_apis.models import IMAGE_GEN_MODEL

ROOT_DIR = Path(__file__).resolve().parent.parent.parent

def image_provider_configured():
    return bool(os.getenv("CLOUDFLARE_ACCOUNT_ID") and os.getenv("CLOUDFLARE_API_TOKEN"))

def _reserve_image():
    day = datetime.now(timezone.utc).date().isoformat()
    limit = int(os.getenv("IMAGE_DAILY_LIMIT", "30"))
    with sqlite3.connect(ROOT_DIR / "image_usage.sqlite") as conn:
        conn.execute("CREATE TABLE IF NOT EXISTS image_usage (day TEXT PRIMARY KEY, count INTEGER NOT NULL)")
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute("SELECT count FROM image_usage WHERE day = ?", (day,)).fetchone()
        if row and row[0] >= limit or limit <= 0:
            raise RuntimeError("Daily image generation limit reached.")
        conn.execute(
            "INSERT INTO image_usage VALUES (?, 1) ON CONFLICT(day) DO UPDATE SET count = count + 1",
            (day,),
        )

def generate_image_bytes(prompt: str) -> bytes:
    if not image_provider_configured():
        raise RuntimeError("Cloudflare image generation is not configured.")
    _reserve_image()
    account = os.environ["CLOUDFLARE_ACCOUNT_ID"].strip()
    token = os.environ["CLOUDFLARE_API_TOKEN"].strip()
    url = f"https://api.cloudflare.com/client/v4/accounts/{account}/ai/run/{IMAGE_GEN_MODEL}"
    request = Request(
        url,
        data=json.dumps({"prompt": prompt[:2048], "steps": 4}).encode("utf-8"),
        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urlopen(request, timeout=60) as response:
            payload = json.load(response)
    except HTTPError as exc:
        raise RuntimeError(f"Cloudflare image generation returned HTTP {exc.code}.") from None
    if not payload.get("success") or not payload.get("result", {}).get("image"):
        raise RuntimeError("Cloudflare did not return an image.")
    image = base64.b64decode(payload["result"]["image"], validate=True)
    if not image.startswith(b"\xff\xd8\xff"):
        raise RuntimeError("Unexpected image format returned by Cloudflare.")
    return image
