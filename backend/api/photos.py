"""Private photo storage: a local folder for now, which Git ignores.

Photos are never public. The API gives out links that work for a few minutes.
"""

import hashlib
import hmac
import io
import os
import secrets
import threading
import time
from pathlib import Path
from uuid import UUID, uuid4

from fastapi import APIRouter, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse
from PIL import Image, ImageOps

from mcp_servers.complaint.store import as_json, database

from .errors import ApiError, invalid_input


router = APIRouter()
MAX_PHOTOS = 3
MAX_BYTES = 5 * 1024 * 1024
MAX_PIXELS = 50_000_000  # a small file can hold a huge picture that would fill the memory
LINK_SECONDS = 300
LINK_KEY = secrets.token_bytes(32)  # new at every start, so old links stop working
TYPES = {".jpg": "image/jpeg", ".png": "image/png", ".webp": "image/webp"}
FORMATS = {".jpg": "JPEG", ".png": "PNG", ".webp": "WEBP"}
ONE_AT_A_TIME = threading.Lock()  # opened photos need a lot of memory


def folder():
    return Path(os.getenv("FIXFLOW_PHOTO_DIR") or Path(__file__).resolve().parents[2] / "data" / "uploads")


def find_type(data):
    """Look at the first bytes. The name and type sent by the browser can be wrong."""
    if data.startswith(b"\xff\xd8\xff"):
        return ".jpg"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return ".png"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return ".webp"
    raise ApiError("photo_type", "Photos must be JPEG, PNG or WebP images.")


def remove_metadata(suffix, data):
    """Return the photo upright and without hidden data, such as the place, time and phone model.

    Only the pixels are copied into a new file, so nothing else can be left behind.
    """
    try:
        with ONE_AT_A_TIME, Image.open(io.BytesIO(data), formats=[FORMATS[suffix]]) as photo:
            if photo.width * photo.height > MAX_PIXELS:
                raise ApiError("photo_too_large", "This photo has too many pixels. Please send a smaller one.")
            # Phones often save a photo sideways, with a note on how to turn it. Turn it before the note is lost.
            upright = ImageOps.exif_transpose(photo)
            see_through = suffix != ".jpg" and upright.has_transparency_data
            upright = upright.convert("RGBA" if see_through else "RGB")
            upright.info.clear()
            clean = io.BytesIO()
            upright.save(clean, FORMATS[suffix], **({} if suffix == ".png" else {"quality": 90}))
    except ApiError:
        raise
    except Exception as error:  # a damaged file can fail in many ways
        raise ApiError("photo_type", "A photo could not be opened. Please send a JPEG, PNG or WebP image.") from error
    return clean.getvalue()


async def read_uploads(uploads):
    """Return (file type, clean bytes) for each photo, or raise the error from the API contract."""
    # A browser form without a chosen photo sends one empty file without a name.
    uploads = [upload for upload in uploads if upload.filename or upload.size]
    if len(uploads) > MAX_PHOTOS:
        raise invalid_input({"photos": f"You can add up to {MAX_PHOTOS} photos."})
    photos = []
    for upload in uploads:
        data = await upload.read(MAX_BYTES + 1)
        if len(data) > MAX_BYTES:
            raise ApiError("photo_too_large", "Each photo can be at most 5 MB.")
        photos.append((find_type(data), data))
    return [(suffix, await run_in_threadpool(remove_metadata, suffix, data)) for suffix, data in photos]


def save(photos):
    """Store the photos under random names and return the names."""
    paths = []
    try:
        folder().mkdir(parents=True, exist_ok=True, mode=0o700)
        for suffix, data in photos:
            paths.append(f"{uuid4()}{suffix}")
            (folder() / paths[-1]).write_bytes(data)
    except OSError as error:
        delete(paths)
        raise ConnectionError("The photo storage could not be used") from error
    return paths


def delete(paths):
    for path in paths:
        (folder() / path).unlink(missing_ok=True)


async def load_photo(path):
    """Give a stored photo to the Complaint Analysis agent."""
    return TYPES[Path(path).suffix], await run_in_threadpool((folder() / path).read_bytes)


def sign(photo_id, expires):
    return hmac.new(LINK_KEY, f"{photo_id}:{expires}".encode(), hashlib.sha256).hexdigest()


def link(request, photo_id):
    expires = int(time.time()) + LINK_SECONDS
    url = request.url_for("get_photo", photo_id=str(photo_id))
    return str(url.include_query_params(expires=expires, signature=sign(photo_id, expires)))


def as_item(request, photo):
    """One photo in the form of the contract. The row needs photo_id, kind and created_at."""
    return as_json({"photo_id": photo["photo_id"], "kind": photo["kind"], "url": link(request, photo["photo_id"]),
                    "created_at": photo["created_at"]})


@router.get("/photos/{photo_id}")
def get_photo(photo_id: str, expires: str = "", signature: str = ""):
    """Open a link made by link(). It needs no login, because an <img> tag cannot send one."""
    not_found = ApiError("not_found", "This photo does not exist or its link has expired.")
    if not hmac.compare_digest(sign(photo_id, expires).encode(), signature.encode()) or int(expires) < time.time():
        raise not_found
    with database() as db:
        row = db.execute("SELECT storage_path FROM complaint_photos WHERE photo_id = %s",
                         (UUID(photo_id),)).fetchone()
    path = folder() / row["storage_path"] if row else None
    if path is None or not path.is_file():
        raise not_found
    return FileResponse(path, media_type=TYPES[path.suffix],
                        headers={"Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff"})
