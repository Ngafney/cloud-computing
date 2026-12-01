"""The static website function (web/app.py): content types, caching, SPA fallback, safety."""
import base64
import gzip
import importlib.util
import json
import os
from pathlib import Path

import pytest

WEB_APP = Path(os.path.abspath(__file__)).parents[2] / "web" / "app.py"
PNG = b"\x89PNG\r\n\x1a\n" + bytes(range(256))


@pytest.fixture(scope="module")
def web():
    spec = importlib.util.spec_from_file_location("studypartner_web_app", WEB_APP)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def dist(tmp_path):
    root = tmp_path / "dist"
    (root / "assets").mkdir(parents=True)
    (root / "index.html").write_text("<!doctype html><title>StudyPartner</title><div id=root></div>", "utf-8")
    (root / "assets" / "index-abc123.js").write_text("console.log('héllo');" * 200, "utf-8")
    (root / "assets" / "index-abc123.css").write_text("body{margin:0}", "utf-8")
    (root / "assets" / "logo-def456.png").write_bytes(PNG)
    (root / "assets" / "font-1.woff2").write_bytes(b"wOF2" + b"\x00" * 20)
    (root / "favicon.ico").write_bytes(b"\x00\x00\x01\x00")
    (root / "pdf.worker.min.mjs").write_text("export default 1;", "utf-8")
    (tmp_path / "secret.txt").write_text("outside the site", "utf-8")
    return str(root)


def request(web, dist, path, method="GET", headers=None):
    event = {"rawPath": path, "headers": headers or {},
             "requestContext": {"http": {"method": method, "path": path}}}
    return web.handler(event, None, dist_dir=dist)


def body_of(response):
    data = response["body"]
    raw = base64.b64decode(data) if response.get("isBase64Encoded") else data.encode("utf-8")
    if response["headers"].get("content-encoding") == "gzip":
        raw = gzip.decompress(raw)
    return raw


@pytest.mark.parametrize("path,content_type", [
    ("/", "text/html; charset=utf-8"),
    ("/index.html", "text/html; charset=utf-8"),
    ("/assets/index-abc123.js", "text/javascript; charset=utf-8"),
    ("/assets/index-abc123.css", "text/css; charset=utf-8"),
    ("/assets/logo-def456.png", "image/png"),
    ("/assets/font-1.woff2", "font/woff2"),
    ("/favicon.ico", "image/x-icon"),
    ("/pdf.worker.min.mjs", "text/javascript; charset=utf-8"),
])
def test_files_are_served_with_the_right_content_type(web, dist, path, content_type):
    response = request(web, dist, path)
    assert response["statusCode"] == 200
    assert response["headers"]["content-type"] == content_type
    assert response["headers"]["x-content-type-options"] == "nosniff"


def test_text_is_plain_and_binary_is_base64(web, dist):
    html = request(web, dist, "/")
    assert html["isBase64Encoded"] is False and "<div id=root>" in html["body"]
    image = request(web, dist, "/assets/logo-def456.png")
    assert image["isBase64Encoded"] is True and base64.b64decode(image["body"]) == PNG


def test_cache_headers(web, dist):
    assert request(web, dist, "/assets/index-abc123.js")["headers"]["cache-control"] == \
        "public, max-age=31536000, immutable"
    assert request(web, dist, "/assets/logo-def456.png")["headers"]["cache-control"] == \
        "public, max-age=31536000, immutable"
    for path in ("/", "/index.html", "/courses/123", "/favicon.ico", "/config.json"):
        assert request(web, dist, path)["headers"]["cache-control"] == "no-cache", path


def test_unknown_app_routes_fall_back_to_index_html(web, dist):
    for path in ("/courses", "/courses/abc/lectures/def", "/login/", "/a/b/c/d"):
        response = request(web, dist, path)
        assert response["statusCode"] == 200 and "<div id=root>" in response["body"], path
        assert response["headers"]["content-type"] == "text/html; charset=utf-8"


def test_missing_files_are_real_404s(web, dist):
    for path in ("/assets/old-build-999.js", "/assets/nothing", "/missing.png", "/robots.txt"):
        response = request(web, dist, path)
        assert response["statusCode"] == 404 and "<div id=root>" not in response["body"], path


@pytest.mark.parametrize("path", [
    "/../secret.txt", "/assets/../../secret.txt", "/%2e%2e/secret.txt", "/..%2fsecret.txt",
    "/assets/..%2f..%2fsecret.txt", "/..\\secret.txt", "/%2e%2e%5csecret.txt", "//../secret.txt",
    "/assets/%00/../../secret.txt", "/....//secret.txt",
])
def test_path_traversal_is_blocked(web, dist, path):
    response = request(web, dist, path)
    assert b"outside the site" not in body_of(response)
    assert response["statusCode"] in (200, 404)
    if response["statusCode"] == 200:                       # at most the app shell, never the file
        assert "<div id=root>" in response["body"]


def test_resolve_never_leaves_the_site_folder(web, dist):
    assert web.resolve("/index.html", dist).endswith("index.html")
    assert web.resolve("/assets/index-abc123.js", dist) is not None
    for path in ("/../secret.txt", "/assets/../../secret.txt", "/nope.html", "/assets"):
        assert web.resolve(path, dist) is None


def test_config_json_tells_the_frontend_where_the_api_is(web, dist, monkeypatch):
    monkeypatch.setenv("API_URL", "https://abc123.lambda-url.us-east-1.on.aws/")
    response = request(web, dist, "/config.json")
    assert response["statusCode"] == 200
    assert response["headers"]["content-type"].startswith("application/json")
    assert response["headers"]["cache-control"] == "no-cache"
    assert json.loads(response["body"]) == {"apiUrl": "https://abc123.lambda-url.us-east-1.on.aws"}
    monkeypatch.delenv("API_URL")
    assert json.loads(request(web, dist, "/config.json")["body"]) == {"apiUrl": ""}


def test_text_is_gzipped_when_the_browser_accepts_it(web, dist):
    plain = request(web, dist, "/assets/index-abc123.js")
    assert "content-encoding" not in plain["headers"] and plain["isBase64Encoded"] is False
    zipped = request(web, dist, "/assets/index-abc123.js", headers={"Accept-Encoding": "gzip, deflate, br"})
    assert zipped["headers"]["content-encoding"] == "gzip" and zipped["isBase64Encoded"] is True
    assert zipped["headers"]["vary"] == "accept-encoding"
    assert body_of(zipped) == body_of(plain) and len(zipped["body"]) < len(plain["body"])
    image = request(web, dist, "/assets/logo-def456.png", headers={"accept-encoding": "gzip"})
    assert "content-encoding" not in image["headers"]       # images are already compressed


def test_only_get_and_head_are_allowed(web, dist):
    for method in ("POST", "PUT", "DELETE", "PATCH"):
        assert request(web, dist, "/", method=method)["statusCode"] == 405
    head = request(web, dist, "/", method="HEAD")
    assert head["statusCode"] == 200 and head["body"] == ""
    assert head["headers"]["content-type"] == "text/html; charset=utf-8"


def test_a_deployment_without_a_built_frontend_says_so(web, tmp_path):
    response = request(web, str(tmp_path / "no-dist-here"), "/")
    assert response["statusCode"] == 200 and "has not been built" in response["body"]
    assert request(web, str(tmp_path / "no-dist-here"), "/config.json")["statusCode"] == 200


def test_oversized_files_are_refused_instead_of_crashing_lambda(web, dist):
    (Path(dist) / "assets" / "huge.bin").write_bytes(b"\x00" * (web.MAX_BODY_BYTES + 1))
    assert request(web, dist, "/assets/huge.bin")["statusCode"] == 500
