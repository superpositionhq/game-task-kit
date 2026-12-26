"""Binary media uploads for temporary, provider-scoped review files."""

import http.client
import json
import secrets
import sys
import time
from concurrent.futures import ThreadPoolExecutor, wait
from contextlib import contextmanager
from urllib.parse import urlsplit

from records import require

OPENAI = "api.openai.com"
GEMINI = "generativelanguage.googleapis.com"


def request(host, method, path, headers, body=None, *, start=False):
    client = http.client.HTTPSConnection(host, timeout=300, blocksize=256 * 1024)
    try:
        client.request(method, path, body=body, headers=headers)
        reply = client.getresponse()
        require(
            200 <= reply.status < 300,
            f"{host} returned HTTP {reply.status}. Check request before retry.",
        )
        if start:
            return reply.getheader("X-Goog-Upload-URL", "")
        data = reply.read(8 << 20)
        return json.loads(data) if data else {}
    finally:
        client.close()


def post(host, path, headers, body, *, start=False):
    return request(
        host,
        "POST",
        path,
        {**headers, "Content-Type": "application/json"},
        json.dumps(body).encode(),
        start=start,
    )


def remove(host, path, headers):
    try:
        result = request(host, "DELETE", path, headers)
        if host == OPENAI:
            require(
                isinstance(result, dict) and result.get("deleted") is True,
                "deletion unconfirmed",
            )
    except (OSError, http.client.HTTPException, ValueError):
        # Preserve the review and surface the resource for manual cleanup.
        print(
            f"Warning: verify deletion of temporary file {host}{path}", file=sys.stderr
        )


def valid_id(value):
    return bool(value) and all(
        c.isascii() and (c.isalnum() or c in "-_") for c in value
    )


def upload_frame(headers, jpeg):
    boundary = secrets.token_hex(24)
    fields = {
        "purpose": "vision",
        "expires_after[anchor]": "created_at",
        "expires_after[seconds]": "3600",
    }
    prefix = "".join(
        f'--{boundary}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'
        for k, v in fields.items()
    )
    prefix += (
        f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="frame.jpg"\r\n'
        "Content-Type: image/jpeg\r\n\r\n"
    )
    body = prefix.encode() + jpeg + f"\r\n--{boundary}--\r\n".encode()
    result = request(
        OPENAI,
        "POST",
        "/v1/files",
        {**headers, "Content-Type": f"multipart/form-data; boundary={boundary}"},
        body,
    )
    require(valid_id(result.get("id")), "invalid OpenAI file ID")
    return result["id"]


@contextmanager
def frame_files(headers, frames):
    with ThreadPoolExecutor(max_workers=4) as pool:
        jobs = []
        try:
            for frame in frames:
                jobs.append(pool.submit(upload_frame, headers, frame))
            yield [job.result() for job in jobs]
        finally:
            # A failed upload can finish before successful siblings.
            wait(jobs)
            for job in jobs:
                if not job.cancelled() and job.exception() is None:
                    pool.submit(remove, OPENAI, "/v1/files/" + job.result(), headers)


@contextmanager
def video_file(headers, clip, mime):
    size = str(clip.stat().st_size)
    location = post(
        GEMINI,
        "/upload/v1beta/files",
        {
            **headers,
            "X-Goog-Upload-Protocol": "resumable",
            "X-Goog-Upload-Command": "start",
            "X-Goog-Upload-Header-Content-Length": size,
            "X-Goog-Upload-Header-Content-Type": mime,
        },
        {"file": {"display_name": "review" + clip.suffix}},
        start=True,
    )
    url = urlsplit(location)
    require(
        url.scheme == "https"
        and url.netloc in (GEMINI, GEMINI + ":443")
        and url.path.startswith("/")
        and not url.fragment,
        "unexpected Gemini upload endpoint",
    )
    target = url.path + ("?" + url.query if url.query else "")
    with clip.open("rb") as stream:
        info = request(
            GEMINI,
            "POST",
            target,
            {
                "Content-Type": mime,
                "Content-Length": size,
                "X-Goog-Upload-Offset": "0",
                "X-Goog-Upload-Command": "upload, finalize",
            },
            stream,
        )["file"]
    name = info["name"]
    require(
        name.startswith("files/") and valid_id(name[6:]), "invalid Gemini file name"
    )
    path = "/v1beta/" + name
    try:
        deadline = time.monotonic() + 600
        while info.get("state") == "PROCESSING":
            require(time.monotonic() < deadline, "Gemini video processing timed out")
            time.sleep(2)
            info = request(GEMINI, "GET", path, headers)
        require(
            info.get("state") == "ACTIVE"
            and info.get("name") == name
            and info.get("uri") == "https://" + GEMINI + path,
            "Gemini video unavailable",
        )
        yield info["uri"]
    finally:
        remove(GEMINI, path, headers)
