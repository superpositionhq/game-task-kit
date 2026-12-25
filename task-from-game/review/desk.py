"""Single reviewer loopback desk. Never serve the workspace, paths or identity map."""

import datetime as dt
import json
import os
import secrets
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from uuid import uuid4

from records import ASSETS, digest, file_digest, index, read, record, require, save


def restricted_digests(graph):
    """Carry exclusions through copies, retakes and every declared derivative."""
    hidden = set()
    children = {}
    for row in graph.values():
        if row["kind"] != "Evidence":
            continue
        ev = row["data"]
        sha = ev["bytes_sha256"]
        build = graph[ev["build_id"]]["data"]
        if build["role"] not in ("starter", "candidate", "reference", "golden"):
            hidden.add(sha)
        if (
            build["attempt_id"]
            and graph[build["attempt_id"]]["data"]["phase"] != "development"
        ):
            hidden.add(sha)
        for parent in ev["derived_from"]:
            source = graph[parent]["data"]["bytes_sha256"]
            children.setdefault(source, set()).add(sha)
    pending = list(hidden)
    while pending:
        for sha in children.get(pending.pop(), ()):
            if sha not in hidden:
                hidden.add(sha)
                pending.append(sha)
    return hidden


def prepare(
    snapshot, rows, playlist, reviewer, unblind, *, finalize=False, results=None
):
    graph = index(rows)
    hidden = restricted_digests(graph)
    order = []
    media = []
    grades = []
    bindings = {}
    # The playlist is a sealed, pre-randomized projection with reviewer-safe labels.
    for clip in playlist:
        key = clip["evidence"]
        require(key not in bindings, "duplicate playlist evidence")
        ev = graph[key]["data"]
        require(
            graph[key]["kind"] == "Evidence" and ev["kind"] in ("webm", "mp4"),
            "not video",
        )
        require(
            ev["bytes_sha256"] not in hidden, "holdout or private control in discovery"
        )
        pts = clip.get("pts_us", [])
        require(
            all(type(t) is int and t >= 0 for t in pts) and pts == sorted(set(pts)),
            "bad PTS",
        )
        media.append(
            (snapshot.parent / "media" / ev["bytes_sha256"], "video/" + ev["kind"])
        )
        bindings[key] = len(order)
        order.append(
            {
                "scene": clip["scene"],
                "label": clip["label"],
                "pts": pts,
                "take": clip.get("take", "original"),
                "warning": clip.get("warning", ""),
            }
        )
        grades.append(
            [
                {
                    "status": r["data"]["status"],
                    "reward": r["data"]["reward"],
                    "verifier": r["data"]["verifier_revision"],
                }
                for r in rows
                if r["kind"] == "Grade" and r["data"]["build_id"] == ev["build_id"]
            ]
        )
        if unblind and results:
            grades[-1].extend(results.get(ev["build_id"], []))
    require(order, "empty playlist")
    require(
        len({(c["scene"], c["label"], c["take"]) for c in order}) == len(order),
        "ambiguous clip",
    )
    session = digest([snapshot.stem, playlist, reviewer])
    folder = snapshot.parent / "journals" / session
    folder.mkdir(parents=True, exist_ok=True)
    lock = threading.Lock()
    history = []

    def restore(packet):
        event = packet["event"]
        index([event])
        require(event["kind"] == "HumanEvent", "invalid event")
        data = event["data"]
        require(
            len(data["evidence_ids"]) == 1 and data["evidence_ids"][0] in bindings,
            "unbound review event",
        )
        require(
            data["reviewer"] == reviewer and data["review_item_id"] == session,
            "wrong reviewer session",
        )
        previous = digest(history[-1]) if history else session
        require(packet["previous"] == previous, "journal chain broken")
        history.append(packet)

    for path in sorted(folder.glob("*.json")):
        packet = read(path)
        require(
            path.name == f"{len(history):08d}-{digest(packet)}.json",
            "journal binding mismatch",
        )
        restore(packet)

    lock_path = folder / "blind.lock"
    receipt = {
        "session": session,
        "count": len(history),
        "head": digest(history[-1]) if history else None,
        "events": [packet["event"] for packet in history],
    }
    if finalize:
        require(history, "empty review")
        obsolete = {event["data"]["supersedes"] for event in receipt["events"]}
        covered = {
            e["data"]["evidence_ids"][0]
            for e in receipt["events"]
            if e["id"] not in obsolete
        }
        require(
            all(
                key in covered
                for key in bindings
                if graph[graph[key]["data"]["build_id"]]["data"]["role"] == "candidate"
            ),
            "review every candidate clip before locking",
        )
        if not lock_path.exists():
            save(lock_path, receipt)
    if lock_path.exists():
        require(read(lock_path) == receipt, "locked journal changed")
        require(finalize or unblind, "sealed review is read only")
    else:
        require(not unblind, "lock the blind review first")
    if finalize:
        return lock_path

    def project(packet):
        e = packet["event"]
        d = e["data"]
        return {
            "id": e["id"],
            "clip": bindings[d["evidence_ids"][0]],
            "note": d["note"],
            "choice": d["choice"],
            "at": packet["at_us"],
            "supersedes": d["supersedes"],
        }

    def state():
        with lock:
            return {
                "clips": order,
                "events": [project(p) for p in history],
                "scores": grades if unblind else None,
            }

    def append(body):
        with lock:
            require(
                not unblind and not lock_path.exists(), "locked sessions are read only"
            )
            i, at, note = body["clip"], body["at"], body["note"]
            require(
                type(i) is int and 0 <= i < len(order) and type(at) is int and at >= 0,
                "invalid bookmark",
            )
            require(isinstance(note, str) and len(note) <= 8000, "invalid note")
            require(
                body["choice"] in ("works", "concern", "abstain", "missing", "noted"),
                "bad choice",
            )
            old = body.get("supersedes")
            if old is not None:
                require(
                    any(
                        p["event"]["id"] == old and project(p)["clip"] == i
                        for p in history
                    )
                    and all(p["event"]["data"]["supersedes"] != old for p in history),
                    "stale edit",
                )
            src = media[i][0]
            require(file_digest(src) == src.name, "media changed")
            data = {
                "reviewer": reviewer,
                "utc": dt.datetime.now(dt.UTC).isoformat(),
                "review_item_id": session,
                "evidence_ids": [playlist[i]["evidence"]],
                "note": note,
                "choice": body["choice"],
                "supersedes": old,
            }
            packet = {
                "event": record("HumanEvent", uuid4().hex, data),
                "at_us": at,
                "previous": digest(history[-1]) if history else session,
            }
            target = folder / f"{len(history):08d}-{digest(packet)}.json"
            temp = folder / (uuid4().hex + ".tmp")
            save(temp, packet)
            with temp.open("rb+") as f:
                os.fsync(f.fileno())
            temp.rename(target)
            restore(packet)
            return project(packet)

    return state, append, media


def server(snapshot, rows, playlist, reviewer, unblind=False, results=None):
    state, append, media = prepare(
        snapshot, rows, playlist, reviewer, unblind, results=results
    )
    prefix = "/" + secrets.token_urlsafe(32) + "/"

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def headers_for(self, status, mime, length):
            self.send_response(status)
            self.send_header("Content-Type", mime)
            self.send_header("Content-Length", str(length))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header(
                "Content-Security-Policy",
                "default-src 'self'; style-src 'unsafe-inline'; frame-ancestors 'none'; base-uri 'none'",
            )

        def reply(self, data, mime="application/json"):
            if not isinstance(data, bytes):
                data = json.dumps(data).encode()
            self.headers_for(200, mime, len(data))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            if self.headers.get("Host") != host or not self.path.startswith(prefix):
                return self.send_error(404)
            route = self.path[len(prefix) :]
            if route in ("", "desk.js"):
                return self.reply(
                    (ASSETS / (route or "desk.html")).read_bytes(),
                    "text/javascript" if route else "text/html; charset=utf-8",
                )
            if route == "state":
                return self.reply(state())
            for i, (path, mime) in enumerate(media):
                if route == str(i):
                    return self.video(path, mime)
            self.send_error(404)

        def video(self, path, mime):
            with path.open("rb") as f:
                size = os.fstat(f.fileno()).st_size
                start, end = 0, size - 1
                partial = self.headers.get("Range")
                if partial:
                    try:
                        require(partial.startswith("bytes="), "range")
                        left, right = partial[6:].split("-")
                        start = int(left) if left else max(0, size - int(right))
                        if left and right:
                            end = min(int(right), end)
                        require(0 <= start <= end < size, "range")
                    except ValueError:
                        return self.send_error(416)
                count = end - start + 1
                self.headers_for(206 if partial else 200, mime, count)
                self.send_header("Accept-Ranges", "bytes")
                if partial:
                    self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
                self.end_headers()
                f.seek(start)
                while count:
                    chunk = f.read(min(count, 256 * 1024))
                    if not chunk:
                        break
                    self.wfile.write(chunk)
                    count -= len(chunk)

        def do_POST(self):
            if (
                self.path != prefix + "events"
                or self.headers.get("Host") != host
                or self.headers.get("Origin") != "http://" + host
                or self.headers.get("Content-Type") != "application/json"
            ):
                return self.send_error(403)
            try:
                n = int(self.headers["Content-Length"])
                require(0 < n < 65536, "bad length")
                event = append(json.loads(self.rfile.read(n)))
            except (ValueError, KeyError, TypeError, OSError):
                return self.send_error(409)
            self.reply(event)

    httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    host = f"127.0.0.1:{httpd.server_port}"
    return httpd, "http://" + host + prefix


def serve(*args):
    httpd, url = server(*args)
    print(url, flush=True)
    with httpd:
        try:
            httpd.serve_forever()
        except KeyboardInterrupt:
            pass
