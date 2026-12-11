"""Core osu!collection fetching, beatmap downloads, and collection.db writing.

This project is an independent desktop GUI implementation of the public
osu!collector collection workflow. It does not embed or redistribute the
original osu-collect binary.
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
import json
import os
from pathlib import Path
import re
import tempfile
import threading
import time
from typing import Callable, Iterable
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen
import zipfile

API_BASE = "https://osucollector.com/api/collections/"
USER_AGENT = "ziads-osu-collection-downloader/1.0 (+https://github.com/ziadsbai/ziads-osu-collection-downloader)"

# Public community mirrors. They are tried in order; a failed host does not
# prevent the remaining mirrors from being attempted.
MIRRORS: tuple[tuple[str, str], ...] = (
    ("osu!direct", "https://osu.direct/api/d/{id}"),
    ("Nerinyan", "https://api.nerinyan.moe/d/{id}"),
    ("catboy.best", "https://catboy.best/d/{id}"),
    ("Beatconnect", "https://beatconnect.io/b/{id}"),
    ("Sayobot", "https://txy1.sayobot.cn/beatmaps/download/full/{id}"),
    ("Hinamizawa", "https://mirror.hinamizawa.ai/api/v1/hinai/d/{id}"),
)

ProgressCallback = Callable[[dict], None]


class CollectError(Exception):
    """Expected user-facing collection or download error."""


@dataclass(frozen=True)
class BeatmapSet:
    set_id: int
    checksums: tuple[str, ...]
    beatmap_ids: tuple[int, ...]


@dataclass(frozen=True)
class Collection:
    collection_id: int
    name: str
    description: str
    uploader: str
    beatmap_count: int
    favourites: int
    beatmapsets: tuple[BeatmapSet, ...]
    unknown_checksums: tuple[int, ...] = ()

    @property
    def set_count(self) -> int:
        return len(self.beatmapsets)

    @property
    def checksums(self) -> tuple[str, ...]:
        # Preserve insertion order while avoiding duplicates.
        return tuple(dict.fromkeys(
            checksum
            for beatmapset in self.beatmapsets
            for checksum in beatmapset.checksums
        ))


def extract_collection_id(value: str) -> int:
    """Accept either a numeric collection ID or a normal osu!collector URL."""
    text = (value or "").strip()
    if not text:
        raise CollectError("Enter an osu!collector collection URL or ID.")
    match = re.search(r"(?:osucollector\.com/collections/)?(\d+)", text, re.I)
    if not match:
        raise CollectError("That does not look like a collection URL or numeric ID.")
    return int(match.group(1))


def _request_json(url: str, timeout: int = 25) -> dict:
    request = Request(url, headers={
        "User-Agent": USER_AGENT,
        "Accept": "application/json",
    })
    try:
        with urlopen(request, timeout=timeout) as response:
            payload = response.read(12 * 1024 * 1024 + 1)
    except HTTPError as exc:
        if exc.code == 404:
            raise CollectError("Collection not found. Check the ID or URL.") from exc
        raise CollectError(f"Collection service returned HTTP {exc.code}.") from exc
    except (URLError, TimeoutError, OSError) as exc:
        reason = getattr(exc, "reason", exc)
        raise CollectError(f"Could not reach osu!collector: {reason}") from exc
    if len(payload) > 12 * 1024 * 1024:
        raise CollectError("Collection response was unusually large; refusing to load it.")
    try:
        data = json.loads(payload.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise CollectError("osu!collector returned an unreadable response.") from exc
    if not isinstance(data, dict):
        raise CollectError("osu!collector returned an unexpected response format.")
    return data


def fetch_collection(value: str) -> Collection:
    collection_id = extract_collection_id(value)
    data = _request_json(f"{API_BASE}{collection_id}")

    beatmapsets: list[BeatmapSet] = []
    for item in data.get("beatmapsets", []) or []:
        if not isinstance(item, dict):
            continue
        try:
            set_id = int(item.get("id"))
        except (TypeError, ValueError):
            continue
        checksums: list[str] = []
        beatmap_ids: list[int] = []
        for beatmap in item.get("beatmaps", []) or []:
            if not isinstance(beatmap, dict):
                continue
            try:
                beatmap_id = int(beatmap.get("id"))
                beatmap_ids.append(beatmap_id)
            except (TypeError, ValueError):
                pass
            checksum = str(beatmap.get("checksum") or "").strip().lower()
            if re.fullmatch(r"[0-9a-f]{32}", checksum):
                checksums.append(checksum)
        beatmapsets.append(BeatmapSet(
            set_id=set_id,
            checksums=tuple(dict.fromkeys(checksums)),
            beatmap_ids=tuple(beatmap_ids),
        ))

    uploader = data.get("uploader") or {}
    if not isinstance(uploader, dict):
        uploader = {}
    name = str(data.get("name") or f"Collection {collection_id}").strip()
    description = str(data.get("description") or "").strip()
    unknown = data.get("unknownChecksums") or []
    unknown_ids: list[int] = []
    for value in unknown:
        try:
            unknown_ids.append(int(value))
        except (TypeError, ValueError):
            continue

    if not beatmapsets:
        raise CollectError("This collection contains no downloadable beatmapsets.")

    return Collection(
        collection_id=collection_id,
        name=name,
        description=description,
        uploader=str(uploader.get("username") or "Unknown"),
        beatmap_count=int(data.get("beatmapCount") or sum(len(x.beatmap_ids) for x in beatmapsets)),
        favourites=int(data.get("favourites") or 0),
        beatmapsets=tuple(beatmapsets),
        unknown_checksums=tuple(unknown_ids),
    )


def _osu_string(value: str) -> bytes:
    """Encode osu! DB's string format (0x0b + ULEB128 length + UTF-8)."""
    raw = value.encode("utf-8")
    length = len(raw)
    encoded = bytearray()
    while True:
        part = length & 0x7F
        length >>= 7
        if length:
            part |= 0x80
        encoded.append(part)
        if not length:
            break
    return b"\x0b" + bytes(encoded) + raw


def build_collection_db(collection_name: str, checksums: Iterable[str]) -> bytes:
    unique = tuple(dict.fromkeys(
        x.lower() for x in checksums if re.fullmatch(r"[0-9a-fA-F]{32}", x or "")
    ))
    if not unique:
        raise CollectError("No beatmap difficulty checksums are available for collection.db.")
    # 20191106 is a widely supported osu!stable collection.db version marker.
    output = bytearray()
    output.extend((20191106).to_bytes(4, "little", signed=True))
    output.extend((1).to_bytes(4, "little", signed=True))
    output.extend(_osu_string(collection_name[:200] or "osu! collection"))
    output.extend(len(unique).to_bytes(4, "little", signed=True))
    for checksum in unique:
        output.extend(_osu_string(checksum))
    return bytes(output)


def write_collection_db(folder: Path, collection: Collection) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    destination = folder / "collection.db"
    data = build_collection_db(collection.name, collection.checksums)
    # Atomic replacement avoids leaving a partially written database behind.
    fd, temporary = tempfile.mkstemp(prefix="collection-", suffix=".tmp", dir=str(folder))
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, destination)
    except Exception:
        try:
            os.unlink(temporary)
        except OSError:
            pass
        raise
    return destination


def _mirror_urls(set_id: int, include_video: bool) -> list[tuple[str, str]]:
    """Build the documented download URL for each configured public mirror."""
    urls: list[tuple[str, str]] = []
    for name, template in MIRRORS:
        url = template.format(id=set_id)
        if name == "Sayobot" and not include_video:
            url = url.replace("/full/", "/novideo/")
        elif name == "Hinamizawa" and not include_video:
            # Hinamizawa's binary streaming endpoint documents noVideo=1.
            url += "?noVideo=1"
        urls.append((name, url))
    return urls


def _download_from_mirror(
    name: str,
    url: str,
    destination: Path,
    cancel_event: threading.Event,
    timeout: int = 45,
) -> tuple[bool, str]:
    request = Request(url, headers={
        "User-Agent": USER_AGENT,
        "Accept": "application/octet-stream, application/zip, */*",
    })
    temporary = destination.with_suffix(destination.suffix + ".part")
    try:
        with urlopen(request, timeout=timeout) as response, temporary.open("wb") as output:
            content_length = response.headers.get("Content-Length")
            if content_length:
                try:
                    if int(content_length) > 800 * 1024 * 1024:
                        return False, f"{name}: file exceeded the 800 MB safety limit"
                except ValueError:
                    pass
            while True:
                if cancel_event.is_set():
                    return False, "Cancelled"
                chunk = response.read(1024 * 512)
                if not chunk:
                    break
                output.write(chunk)
        if not zipfile.is_zipfile(temporary):
            return False, f"{name}: response was not a valid .osz archive"
        with zipfile.ZipFile(temporary) as archive:
            if not any(x.lower().endswith(".osu") for x in archive.namelist()):
                return False, f"{name}: archive contained no .osu difficulty files"
            bad_entry = archive.testzip()
            if bad_entry:
                return False, f"{name}: archive integrity check failed"
        os.replace(temporary, destination)
        return True, name
    except HTTPError as exc:
        return False, f"{name}: HTTP {exc.code}"
    except (URLError, TimeoutError, OSError, zipfile.BadZipFile) as exc:
        return False, f"{name}: {getattr(exc, 'reason', str(exc))}"
    finally:
        try:
            temporary.unlink(missing_ok=True)
        except OSError:
            pass


def _download_set(
    beatmapset: BeatmapSet,
    folder: Path,
    include_video: bool,
    overwrite: bool,
    cancel_event: threading.Event,
) -> tuple[int, str, str]:
    destination = folder / f"{beatmapset.set_id}.osz"
    if not overwrite and destination.exists() and zipfile.is_zipfile(destination):
        return beatmapset.set_id, "skipped", "Already downloaded"
    if cancel_event.is_set():
        return beatmapset.set_id, "cancelled", "Cancelled"

    errors: list[str] = []
    for mirror_name, url in _mirror_urls(beatmapset.set_id, include_video):
        if cancel_event.is_set():
            return beatmapset.set_id, "cancelled", "Cancelled"
        ok, detail = _download_from_mirror(
            mirror_name, url, destination, cancel_event
        )
        if ok:
            return beatmapset.set_id, "downloaded", f"Downloaded via {detail}"
        if detail == "Cancelled":
            return beatmapset.set_id, "cancelled", detail
        errors.append(detail)
    return beatmapset.set_id, "failed", " | ".join(errors[-3:])


def download_collection(
    collection: Collection,
    output_dir: str | Path,
    threads: int = 8,
    overwrite: bool = False,
    include_video: bool = True,
    cancel_event: threading.Event | None = None,
    progress: ProgressCallback | None = None,
) -> dict:
    """Download beatmapsets, rotate mirrors on failure, and write collection.db."""
    folder = Path(output_dir).expanduser().resolve()
    folder.mkdir(parents=True, exist_ok=True)
    cancel = cancel_event or threading.Event()
    worker_count = max(1, min(int(threads), 20))
    total = len(collection.beatmapsets)
    completed = downloaded = skipped = failed = cancelled = 0
    failures: list[dict] = []
    started = time.time()

    def emit(kind: str, **values: object) -> None:
        if progress:
            progress({"type": kind, **values})

    emit("log", message=f"Preparing {total} beatmapsets for ‘{collection.name}’. ")
    emit("log", message=f"Destination: {folder}")

    with ThreadPoolExecutor(max_workers=worker_count, thread_name_prefix="osu-map") as pool:
        futures = {
            pool.submit(
                _download_set, beatmapset, folder,
                include_video, overwrite, cancel
            ): beatmapset.set_id
            for beatmapset in collection.beatmapsets
        }
        for future in as_completed(futures):
            set_id = futures[future]
            try:
                _set_id, status, detail = future.result()
            except Exception as exc:  # keep one bad map from aborting the run
                status, detail = "failed", str(exc)
            completed += 1
            if status == "downloaded":
                downloaded += 1
            elif status == "skipped":
                skipped += 1
            elif status == "cancelled":
                cancelled += 1
            else:
                failed += 1
                failures.append({"set_id": set_id, "reason": detail})
            emit("progress", completed=completed, total=total,
                 downloaded=downloaded, skipped=skipped, failed=failed,
                 cancelled=cancelled, set_id=set_id, status=status, detail=detail)

    db_path = None
    db_error = None
    try:
        db_path = write_collection_db(folder, collection)
        emit("log", message=f"Created {db_path.name} with {len(collection.checksums)} difficulty checksums.")
    except Exception as exc:
        db_error = str(exc)
        emit("log", message=f"Could not create collection.db: {db_error}")

    elapsed = max(0.0, time.time() - started)
    summary = {
        "collection_id": collection.collection_id,
        "name": collection.name,
        "total": total,
        "downloaded": downloaded,
        "skipped": skipped,
        "failed": failed,
        "cancelled": cancelled,
        "elapsed_seconds": round(elapsed, 1),
        "output_dir": str(folder),
        "collection_db": str(db_path) if db_path else None,
        "collection_db_error": db_error,
        "failures": failures,
    }
    emit("done", summary=summary)
    return summary


def load_config(path: Path) -> dict:
    defaults = {
        "output_dir": str(Path.home() / "osu! Collections"),
        "threads": min(8, max(2, os.cpu_count() or 4)),
        "include_video": True,
        "overwrite": False,
        "auto_open_folder": True,
        "last_collection": "",
    }
    try:
        saved = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(saved, dict):
            defaults.update(saved)
    except (OSError, json.JSONDecodeError):
        pass
    try:
        defaults["threads"] = max(1, min(20, int(defaults.get("threads", 8))))
    except (TypeError, ValueError):
        defaults["threads"] = 8
    return defaults


def save_config(path: Path, config: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(config, indent=2, ensure_ascii=False), encoding="utf-8")
