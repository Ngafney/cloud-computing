"""S3 access: the key layout, presigned URLs and conditional writes.

Everything the app stores lives in ONE private bucket:

    users/{user_id}/courses/{course_id}.json             a course
    users/{user_id}/lectures/{lecture_id}/lecture.json   lecture record + metrics
    users/{user_id}/lectures/{lecture_id}/original.pdf   the upload
    users/{user_id}/lectures/{lecture_id}/slides/007.json
    users/{user_id}/lectures/{lecture_id}/analysis.json  deck pre-analysis (slide kinds, builds)
    users/{user_id}/lectures/{lecture_id}/study_guide.md
    users/{user_id}/queue_kick.json                      processing queue: lectures the API started itself, and when
    db/users/{email}.json          sign-in profile (password hash)
    db/config/auth_secret.json     token signing secret
    db/loginfail/{email}.json      failed sign-in counter
    db/spend/{yyyy-mm-dd}.json     daily AI spend guard

S3 is used as the database because DynamoDB is blocked in the lab account.
Safe concurrent updates come from S3 conditional writes (If-Match / If-None-Match).
"""
from __future__ import annotations

import json
import re
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Iterable, List, Optional, Tuple

from .util import error_code

_NOT_FOUND = {"NoSuchKey", "404", "NotFound"}
_CONDITION_FAILED = {"PreconditionFailed", "ConditionalRequestConflict", "412", "409"}

_ID = r"[A-Za-z0-9-]{1,64}"
_PDF_KEY_RE = re.compile(rf"^users/({_ID})/lectures/({_ID})/original\.pdf$")
_SLIDE_KEY_RE = re.compile(r"/slides/(\d{1,4})\.json$")

DB_AUTH_SECRET_KEY = "db/config/auth_secret.json"


class PreconditionFailed(Exception):
    """A conditional write lost the race: the object changed, or already exists."""


# --- Key layout --------------------------------------------------------------

def courses_prefix(user_id: str) -> str:
    return f"users/{user_id}/courses/"


def course_key(user_id: str, course_id: str) -> str:
    return f"users/{user_id}/courses/{course_id}.json"


def lectures_prefix(user_id: str) -> str:
    return f"users/{user_id}/lectures/"


def lecture_prefix(user_id: str, lecture_id: str) -> str:
    return f"users/{user_id}/lectures/{lecture_id}/"


def lecture_key(user_id: str, lecture_id: str) -> str:
    return lecture_prefix(user_id, lecture_id) + "lecture.json"


def pdf_key(user_id: str, lecture_id: str) -> str:
    return lecture_prefix(user_id, lecture_id) + "original.pdf"


def slides_prefix(user_id: str, lecture_id: str) -> str:
    return lecture_prefix(user_id, lecture_id) + "slides/"


def slide_key(user_id: str, lecture_id: str, slide_number: int) -> str:
    return slides_prefix(user_id, lecture_id) + f"{int(slide_number):03d}.json"


def guide_key(user_id: str, lecture_id: str) -> str:
    return lecture_prefix(user_id, lecture_id) + "study_guide.md"


def analysis_key(user_id: str, lecture_id: str) -> str:
    return lecture_prefix(user_id, lecture_id) + "analysis.json"


def queue_kick_key(user_id: str) -> str:
    """When the API last had to start a waiting lecture itself (lecture_queue.py)."""
    return f"users/{user_id}/queue_kick.json"


def db_user_key(email: str) -> str:
    return f"db/users/{email}.json"


def db_loginfail_key(email: str) -> str:
    return f"db/loginfail/{email}.json"


def db_spend_key(day: str) -> str:
    return f"db/spend/{day}.json"


def parse_pdf_key(key: str) -> Optional[Tuple[str, str]]:
    """'users/U/lectures/L/original.pdf' -> (U, L); None for any other key."""
    match = _PDF_KEY_RE.match(key or "")
    return (match.group(1), match.group(2)) if match else None


def slide_number_from_key(key: str) -> Optional[int]:
    match = _SLIDE_KEY_RE.search(key or "")
    return int(match.group(1)) if match else None


# --- S3 client wrapper -------------------------------------------------------

class S3Storage:
    """Thin wrapper around one bucket. `client` is a boto3 S3 client (or a test fake)."""

    def __init__(self, bucket: str, region: str = "us-east-1", client: Any = None):
        self.bucket = bucket
        if client is None:
            import boto3
            from botocore.config import Config as BotoConfig

            client = boto3.client(
                "s3",
                region_name=region,
                # Regional endpoint + SigV4 so presigned URLs work from a browser
                # in every region (the global endpoint can answer with a redirect).
                endpoint_url=f"https://s3.{region}.amazonaws.com",
                config=BotoConfig(
                    signature_version="s3v4",
                    s3={"addressing_style": "virtual"},
                    retries={"max_attempts": 5, "mode": "standard"},
                    max_pool_connections=16,
                ),
            )
        self._s3 = client

    # ---- reads ----
    def get(self, key: str) -> Optional[Tuple[bytes, str]]:
        """(body, etag) or None if the object does not exist."""
        try:
            response = self._s3.get_object(Bucket=self.bucket, Key=key)
        except Exception as exc:
            if error_code(exc) in _NOT_FOUND:
                return None
            raise
        return response["Body"].read(), response.get("ETag", "")

    def get_bytes(self, key: str) -> Optional[bytes]:
        found = self.get(key)
        return found[0] if found else None

    def get_text(self, key: str) -> Optional[str]:
        data = self.get_bytes(key)
        return data.decode("utf-8") if data is not None else None

    def get_json(self, key: str) -> Optional[Tuple[Any, str]]:
        """(document, etag) or None."""
        found = self.get(key)
        if found is None:
            return None
        return json.loads(found[0].decode("utf-8")), found[1]

    def get_json_many(self, keys: Iterable[str]) -> List[Any]:
        """Fetch several JSON documents in parallel. Missing ones come back as None."""
        keys = list(keys)
        if not keys:
            return []

        def fetch(key: str) -> Any:
            found = self.get_json(key)
            return found[0] if found else None

        with ThreadPoolExecutor(max_workers=min(8, len(keys))) as pool:
            return list(pool.map(fetch, keys))

    def size(self, key: str) -> Optional[int]:
        """Object size in bytes, or None if it does not exist."""
        try:
            response = self._s3.head_object(Bucket=self.bucket, Key=key)
        except Exception as exc:
            if error_code(exc) in _NOT_FOUND:
                return None
            raise
        return int(response.get("ContentLength", 0))

    def exists(self, key: str) -> bool:
        return self.size(key) is not None

    def list_keys(self, prefix: str) -> List[str]:
        keys: List[str] = []
        token = None
        while True:
            kwargs = {"Bucket": self.bucket, "Prefix": prefix}
            if token:
                kwargs["ContinuationToken"] = token
            page = self._s3.list_objects_v2(**kwargs)
            keys.extend(item["Key"] for item in page.get("Contents", []))
            token = page.get("NextContinuationToken")
            if not page.get("IsTruncated") or not token:
                return keys

    def list_child_names(self, prefix: str) -> List[str]:
        """Names of the 'folders' directly under a prefix (e.g. the lecture ids)."""
        names: List[str] = []
        token = None
        while True:
            kwargs = {"Bucket": self.bucket, "Prefix": prefix, "Delimiter": "/"}
            if token:
                kwargs["ContinuationToken"] = token
            page = self._s3.list_objects_v2(**kwargs)
            for item in page.get("CommonPrefixes", []):
                names.append(item["Prefix"][len(prefix):].strip("/"))
            token = page.get("NextContinuationToken")
            if not page.get("IsTruncated") or not token:
                return names

    # ---- writes ----
    def put(self, key: str, data: bytes, content_type: str = "application/octet-stream", *,
            if_match: Optional[str] = None, if_none_match: bool = False) -> str:
        """Write an object and return its new ETag.

        if_none_match=True  -> only create (fails if the key exists)
        if_match="<etag>"   -> only overwrite that exact version
        Raises PreconditionFailed when the condition does not hold.
        """
        kwargs = {"Bucket": self.bucket, "Key": key, "Body": data, "ContentType": content_type}
        if if_none_match:
            kwargs["IfNoneMatch"] = "*"
        elif if_match:
            kwargs["IfMatch"] = if_match
        try:
            response = self._s3.put_object(**kwargs)
        except Exception as exc:
            code = error_code(exc)
            conditional = if_none_match or bool(if_match)
            if conditional and (code in _CONDITION_FAILED or code in _NOT_FOUND):
                raise PreconditionFailed(key) from exc
            raise
        return response.get("ETag", "")

    def put_json(self, key: str, document: Any, *, if_match: Optional[str] = None,
                 if_none_match: bool = False) -> str:
        data = json.dumps(document, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        return self.put(key, data, "application/json", if_match=if_match, if_none_match=if_none_match)

    def put_text(self, key: str, text: str, content_type: str = "text/markdown; charset=utf-8") -> str:
        return self.put(key, text.encode("utf-8"), content_type)

    def copy(self, source_key: str, destination_key: str) -> None:
        self._s3.copy_object(
            Bucket=self.bucket, Key=destination_key,
            CopySource={"Bucket": self.bucket, "Key": source_key},
        )

    def delete(self, key: str) -> None:
        self._s3.delete_object(Bucket=self.bucket, Key=key)

    def delete_prefix(self, prefix: str) -> int:
        """Delete every object under a prefix. Returns how many were deleted."""
        if not prefix or not prefix.endswith("/"):
            raise ValueError("refusing to delete a prefix that does not end with '/'")
        keys = self.list_keys(prefix)
        for start in range(0, len(keys), 1000):
            chunk = keys[start:start + 1000]
            self._s3.delete_objects(
                Bucket=self.bucket,
                Delete={"Objects": [{"Key": key} for key in chunk], "Quiet": True},
            )
        return len(keys)

    # ---- presigned URLs ----
    def presign_upload(self, key: str, max_bytes: int, expires_s: int) -> dict:
        """Presigned POST for a browser upload. S3 itself enforces size and type."""
        post = self._s3.generate_presigned_post(
            Bucket=self.bucket,
            Key=key,
            Fields={"Content-Type": "application/pdf"},
            Conditions=[
                ["content-length-range", 1, int(max_bytes)],
                {"Content-Type": "application/pdf"},
            ],
            ExpiresIn=int(expires_s),
        )
        return {"url": post["url"], "fields": post["fields"]}

    def presign_download(self, key: str, expires_s: int, content_type: str = "application/pdf") -> str:
        return self._s3.generate_presigned_url(
            "get_object",
            Params={"Bucket": self.bucket, "Key": key, "ResponseContentType": content_type},
            ExpiresIn=int(expires_s),
        )
