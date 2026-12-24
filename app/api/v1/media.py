from __future__ import annotations

from functools import lru_cache
from urllib.parse import urlparse

import httpx
from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import Response

router = APIRouter(tags=["media"])

_IMAGE_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 Chrome/131.0 Safari/537.36",
    "Accept": "image/avif,image/webp,image/apng,image/svg+xml,image/*,*/*;q=0.8",
}
_IMAGE_REFERERS = {
    "doubanio.com": "https://movie.douban.com/",
    "trakt.tv": "https://trakt.tv/",
}


def _allowed_image_host(host: str) -> bool:
    return any(
        host == domain or host.endswith(f".{domain}")
        for domain in _IMAGE_REFERERS
    )


def _image_headers(url: str) -> dict[str, str]:
    host = (urlparse(url).hostname or "").lower()
    referer = next(
        value for domain, value in _IMAGE_REFERERS.items()
        if host == domain or host.endswith(f".{domain}")
    )
    return {**_IMAGE_HEADERS, "Referer": referer}


@lru_cache(maxsize=256)
def _fetch_poster(url: str) -> tuple[bytes, str]:
    last_error: Exception | None = None
    for _attempt in range(3):
        try:
            with httpx.Client(
                headers=_image_headers(url),
                timeout=25,
                follow_redirects=True,
                trust_env=False,
            ) as client:
                response = client.get(url)
        except httpx.HTTPError as exc:
            last_error = exc
            continue
        content_type = response.headers.get("content-type", "image/jpeg")
        if response.status_code == 200 and content_type.startswith("image/"):
            return response.content, content_type
        last_error = None
    if last_error is not None:
        raise HTTPException(status_code=502, detail="Poster fetch failed") from last_error
    raise HTTPException(status_code=404, detail="Poster unavailable")


@router.get("/media/poster")
def media_poster(url: str = Query(..., min_length=8, max_length=2048)) -> Response:
    parsed = urlparse(url)
    host = (parsed.hostname or "").lower()
    if parsed.scheme not in {"http", "https"} or not _allowed_image_host(host):
        raise HTTPException(status_code=400, detail="Unsupported image host")
    content, content_type = _fetch_poster(url)
    return Response(
        content=content,
        media_type=content_type,
        headers={"Cache-Control": "public, max-age=86400"},
    )
