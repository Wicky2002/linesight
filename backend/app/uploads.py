"""Big uploads straight to Cloud Storage (time-study videos over Cloud Run's 32 MB request cap).

1. POST /time-study/upload-url: the API signs a 15-minute PUT URL for uploads/<id><suffix>.
2. The browser PUTs the video to that URL (the bucket allows it by CORS; see docs/deploy.md).
3. POST /time-study with upload_id: the API downloads it to a temp file, analyses it, deletes it.
   A lifecycle rule on the bucket deletes anything left after a day.

On Cloud Run the service account signs through the IAM API (no key file): it needs
roles/iam.serviceAccountTokenCreator on itself and roles/storage.objectAdmin on the bucket.
"""

from __future__ import annotations

import re
import uuid
from datetime import timedelta
from pathlib import Path

from app.config import settings

PREFIX = "uploads/"
_ID = re.compile(r"^[0-9a-f]{32}\.(mp4|mov|webm|m4v)$")


class UploadsOff(RuntimeError):
    pass


def enabled() -> bool:
    return bool(settings.upload_bucket)


def _bucket():
    if not enabled():
        raise UploadsOff("Big uploads need UPLOAD_BUCKET (a Cloud Storage bucket): see docs/deploy.md")
    from google.cloud import storage

    return storage.Client().bucket(settings.upload_bucket)


def new_id(suffix: str) -> str:
    return f"{uuid.uuid4().hex}{suffix}"


def valid_id(upload_id: str) -> bool:
    return bool(_ID.match(upload_id))


def signed_put_url(upload_id: str, content_type: str) -> str:
    import google.auth
    import google.auth.transport.requests

    creds, _ = google.auth.default()
    creds.refresh(google.auth.transport.requests.Request())
    blob = _bucket().blob(PREFIX + upload_id)
    kwargs = {}
    if getattr(creds, "service_account_email", None) and getattr(creds, "token", None):
        # Cloud Run: no private key, so sign with the IAM API using the access token.
        kwargs = {"service_account_email": creds.service_account_email, "access_token": creds.token}
    return blob.generate_signed_url(
        version="v4", expiration=timedelta(minutes=15), method="PUT", content_type=content_type, **kwargs
    )


def download(upload_id: str, dest: Path, max_bytes: int) -> int:
    """Copy the uploaded object to dest; returns its size. Raises FileNotFoundError or ValueError (too big)."""
    blob = _bucket().get_blob(PREFIX + upload_id)
    if blob is None:
        raise FileNotFoundError(upload_id)
    if (blob.size or 0) > max_bytes:
        blob.delete()
        raise ValueError("too big")
    blob.download_to_filename(str(dest))
    return int(blob.size or 0)


def delete(upload_id: str) -> None:
    try:
        _bucket().blob(PREFIX + upload_id).delete()
    except Exception:  # already gone, or the lifecycle rule will get it
        pass
