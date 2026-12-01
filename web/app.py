"""Tiny static file server for the frontend, run as a Lambda behind a Function URL.

CloudFront is blocked in the lab account, so the built frontend (web/dist,
copied from frontend/dist by scripts/build_web) is served by this function.

- GET /config.json   -> {"apiUrl": "..."} so the frontend finds the API at runtime
- GET /assets/...    -> cached for a year (Vite puts a content hash in the file name)
- GET /anything/else -> the file if it exists, otherwise index.html (single-page app)

Standard library only; nothing outside web/dist can be read.
"""
from __future__ import annotations

import base64
import gzip
import json
import mimetypes
import os
import posixpath
from typing import Dict, Optional, Tuple
from urllib.parse import unquote

DIST_DIR = os.path.realpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "dist"))
MAX_BODY_BYTES = 4_400_000   # Lambda responses are limited to 6 MB after base64 encoding

CONTENT_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".mjs": "text/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".map": "application/json; charset=utf-8",
    ".svg": "image/svg+xml",
    ".txt": "text/plain; charset=utf-8",
    ".xml": "application/xml; charset=utf-8",
    ".webmanifest": "application/manifest+json",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".gif": "image/gif",
    ".webp": "image/webp",
    ".avif": "image/avif",
    ".ico": "image/x-icon",
    ".woff": "font/woff",
    ".woff2": "font/woff2",
    ".ttf": "font/ttf",
    ".otf": "font/otf",
    ".wasm": "application/wasm",
    ".pdf": "application/pdf",
    ".bcmap": "application/octet-stream",
}
COMPRESSIBLE = (".html", ".js", ".mjs", ".css", ".json", ".map", ".svg", ".txt", ".xml", ".webmanifest")
SECURITY_HEADERS = {
    "x-content-type-options": "nosniff",
    "referrer-policy": "strict-origin-when-cross-origin",
    "x-frame-options": "DENY",
}
NOT_BUILT_PAGE = (
    "<!doctype html><meta charset='utf-8'><title>StudyPartner AI</title>"
    "<body style='font-family:sans-serif;max-width:40rem;margin:4rem auto'>"
    "<h1>StudyPartner AI</h1><p>The frontend has not been built into this deployment yet. "
    "Run <code>scripts/build_web</code>, then <code>sam build</code> and <code>sam deploy</code>.</p></body>"
)

_gzip_cache: Dict[str, bytes] = {}


def content_type_for(path: str) -> str:
    extension = os.path.splitext(path)[1].lower()
    return CONTENT_TYPES.get(extension) or mimetypes.guess_type(path)[0] or "application/octet-stream"


def resolve(url_path: str, dist_dir: str = DIST_DIR) -> Optional[str]:
    """Map a URL path to a file inside dist_dir. None if missing or outside it."""
    decoded = unquote(url_path or "/")
    if "\x00" in decoded or "\\" in decoded:
        return None
    relative = posixpath.normpath("/" + decoded).lstrip("/")
    if relative in ("", "."):
        relative = "index.html"
    candidate = os.path.realpath(os.path.join(dist_dir, *relative.split("/")))
    # realpath also resolves symlinks, so nothing outside dist_dir can be reached.
    try:
        if os.path.commonpath([candidate, dist_dir]) != dist_dir:
            return None
    except ValueError:      # e.g. a different drive on Windows
        return None
    return candidate if os.path.isfile(candidate) else None


def _response(status: int, body: bytes, content_type: str, cache_control: str,
              accepts_gzip: bool = False, send_body: bool = True, cache_key: str = "") -> dict:
    headers = {"content-type": content_type, "cache-control": cache_control, **SECURITY_HEADERS}
    is_text = content_type.startswith("text/") or "json" in content_type or "xml" in content_type \
        or "javascript" in content_type
    if accepts_gzip and is_text and len(body) > 1024:
        compressed = _gzip_cache.get(cache_key) if cache_key else None
        if compressed is None:
            compressed = gzip.compress(body, compresslevel=6, mtime=0)
            if cache_key:
                _gzip_cache[cache_key] = compressed
        body = compressed
        headers["content-encoding"] = "gzip"
        headers["vary"] = "accept-encoding"
        is_text = False
    if not send_body:
        return {"statusCode": status, "headers": headers, "body": ""}
    if len(body) > MAX_BODY_BYTES:
        return _response(500, b"This file is too large to be served.", "text/plain; charset=utf-8", "no-cache")
    if is_text:
        try:
            return {"statusCode": status, "headers": headers, "body": body.decode("utf-8"),
                    "isBase64Encoded": False}
        except UnicodeDecodeError:
            pass                # not UTF-8 after all: send the raw bytes instead
    return {"statusCode": status, "headers": headers,
            "body": base64.b64encode(body).decode("ascii"), "isBase64Encoded": True}


def _request(event: dict) -> Tuple[str, str, bool]:
    http = (event.get("requestContext") or {}).get("http") or {}
    method = str(http.get("method") or "GET").upper()
    path = str(event.get("rawPath") or http.get("path") or "/")
    accepts_gzip = False
    for name, value in (event.get("headers") or {}).items():
        if str(name).lower() == "accept-encoding" and "gzip" in str(value).lower():
            accepts_gzip = True
    return method, path, accepts_gzip


def handler(event: dict, context: object = None, dist_dir: str = DIST_DIR) -> dict:
    method, path, accepts_gzip = _request(event or {})
    dist_dir = os.path.realpath(dist_dir)
    if method not in ("GET", "HEAD"):
        return _response(405, b"Method not allowed.", "text/plain; charset=utf-8", "no-cache")
    send_body = method == "GET"

    if path.rstrip("/") == "/config.json":
        config = {"apiUrl": os.environ.get("API_URL", "").rstrip("/")}
        return _response(200, json.dumps(config).encode("utf-8"), CONTENT_TYPES[".json"], "no-cache",
                         send_body=send_body)

    file_path = resolve(path, dist_dir)
    status = 200
    if file_path is None:
        last_segment = path.rstrip("/").rsplit("/", 1)[-1]
        if "." in last_segment or path.startswith("/assets/"):
            # A missing file (e.g. an old asset) must be a real 404, not the app's HTML.
            return _response(404, b"Not found.", "text/plain; charset=utf-8", "no-cache", send_body=send_body)
        file_path = resolve("/index.html", dist_dir)   # single-page app route
        if file_path is None:
            return _response(200, NOT_BUILT_PAGE.encode("utf-8"), CONTENT_TYPES[".html"], "no-cache",
                             send_body=send_body)

    with open(file_path, "rb") as handle:
        body = handle.read()
    relative = os.path.relpath(file_path, dist_dir).replace(os.sep, "/")
    if relative.startswith("assets/"):
        cache_control = "public, max-age=31536000, immutable"
    else:
        cache_control = "no-cache"
    return _response(status, body, content_type_for(file_path), cache_control,
                     accepts_gzip=accepts_gzip, send_body=send_body, cache_key=relative)
