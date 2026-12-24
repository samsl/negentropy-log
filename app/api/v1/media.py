from __future__ import annotations

from functools import lru_cache
from urllib.parse import urlparse

import httpx
from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import Response

router = APIRouter(tags=["media"])

_DOUBAN_IMAGE_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 Chrome/131.0 Safari/537.36",
    "Referer": "https://movie.douban.com/",
    "Accept": "image/avif,image/webp,image/apng,image/svg+xml,image/*,*/*;q=0.8",
}


@lru_cache(maxsize=256)
def _fetch_poster(url: str) -> tuple[bytes, str]:
    try:
        with httpx.Client(
            headers=_DOUBAN_IMAGE_HEADERS,
            timeout=15,
            follow_redirects=True,
            trust_env=False,
        ) as client:
            response = client.get(url)
    except httpx.HTTPError as exc:
        raise HTTPException(status_code=502, detail="Poster fetch failed") from exc
    content_type = response.headers.get("content-type", "image/jpeg")
    if response.status_code != 200 or not content_type.startswith("image/"):
        raise HTTPException(status_code=404, detail="Poster unavailable")
    return response.content, content_type


@router.get("/media/poster")
def media_poster(url: str = Query(..., min_length=8, max_length=2048)) -> Response:
    parsed = urlparse(url)
    host = (parsed.hostname or "").lower()
    if parsed.scheme not in {"http", "https"} or not (
        host == "doubanio.com" or host.endswith(".doubanio.com")
    ):
        raise HTTPException(status_code=400, detail="Unsupported image host")
    content, content_type = _fetch_poster(url)
    return Response(
        content=content,
        media_type=content_type,
        headers={"Cache-Control": "public, max-age=86400"},
    )
