import asyncio
import logging
import os
import threading
from urllib.parse import quote

import boto3
from botocore.exceptions import BotoCoreError, ClientError

logger = logging.getLogger(__name__)

AWS_ACCESS_KEY_ID = os.getenv("AWS_ACCESS_KEY_ID")
AWS_SECRET_ACCESS_KEY = os.getenv("AWS_SECRET_ACCESS_KEY")
AWS_REGION = os.getenv("AWS_REGION", "us-east-1")
S3_BUCKET_NAME = os.getenv("S3_BUCKET_NAME", "scraper-api-assets-2026")


def _build_s3_client():
    config = boto3.session.Config(
        connect_timeout=5,
        read_timeout=10,
        retries={'max_attempts': 2}
    )
    # A private boto3 Session, used only here and only under _CLIENT_LOCK:
    # boto3's shared default session is not safe for concurrent client creation.
    return boto3.session.Session().client(
        "s3",
        region_name=AWS_REGION,
        aws_access_key_id=AWS_ACCESS_KEY_ID,
        aws_secret_access_key=AWS_SECRET_ACCESS_KEY,
        config=config,
    )


# One S3 client per process (Phase 5, 16c). boto3 clients are thread-safe;
# the client is created once, under the lock, and never changed afterwards.
# Keyed by process id, so a forked child builds its own and never uses its
# parent's. A failed creation is not kept: the next upload tries again and
# raises exactly as before.
_CLIENT_LOCK = threading.Lock()
_client = None
_client_pid = None


def _get_s3_client():
    global _client, _client_pid
    pid = os.getpid()
    client = _client
    if client is not None and _client_pid == pid:
        return client
    with _CLIENT_LOCK:
        if _client is None or _client_pid != pid:
            _client = _build_s3_client()
            _client_pid = pid
        return _client


def _upload_screenshot_sync(screenshot_bytes: bytes, filename: str, content_type: str = "image/png") -> str:
    if not screenshot_bytes:
        raise ValueError("Screenshot bytes cannot be empty.")
    if not filename:
        raise ValueError("Filename is required for S3 upload.")
    if not all([AWS_ACCESS_KEY_ID, AWS_SECRET_ACCESS_KEY, S3_BUCKET_NAME]):
        raise ValueError(
            "Missing AWS configuration. Set AWS_ACCESS_KEY_ID, AWS_SECRET_ACCESS_KEY, and S3_BUCKET_NAME."
        )

    s3_key = f"screenshots/{filename}"
    client = _get_s3_client()

    try:
        client.put_object(
            Bucket=S3_BUCKET_NAME,
            Key=s3_key,
            Body=screenshot_bytes,
            ContentType=content_type,
            ContentDisposition="inline",
        )
    except (BotoCoreError, ClientError) as exc:
        logger.exception("Failed to upload screenshot to S3: %s", exc)
        raise RuntimeError("S3 upload failed.") from exc

    encoded_key = quote(s3_key, safe="/")
    return f"https://{S3_BUCKET_NAME}.s3.{AWS_REGION}.amazonaws.com/{encoded_key}"


def upload_screenshot_to_s3_sync(screenshot_bytes: bytes, filename: str, content_type: str = "image/png") -> str:
    """Synchronous uploader for sync scraper contexts."""
    return _upload_screenshot_sync(screenshot_bytes, filename, content_type)


async def upload_screenshot_to_s3(screenshot_bytes: bytes, filename: str, content_type: str = "image/png") -> str:
    """
    Upload screenshot bytes directly to S3 and return a public URL.
    This function is async-friendly and performs the boto3 upload in a worker thread.
    """
    return await asyncio.to_thread(_upload_screenshot_sync, screenshot_bytes, filename, content_type)
