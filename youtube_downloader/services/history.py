from __future__ import annotations

from dataclasses import asdict, dataclass, replace
from datetime import UTC, datetime
from enum import Enum
import json
import os
from pathlib import Path
import re
import stat
from typing import TYPE_CHECKING

from youtube_downloader.core.download_queue import QueueError, decode_policy, queue_url
from youtube_downloader.core.errors import ErrorCode, InvalidMediaURL, redact_technical_detail
from youtube_downloader.core.formats import requested_quality
from youtube_downloader.core.models import DownloadRequest, DownloadResult, MediaType
from youtube_downloader.core.operation import CancellationToken
from .artifacts import FileProof, PublicationProof
from .component_store import safe_path

if TYPE_CHECKING:
    from .queue_store import QueueStore


HISTORY_PAGE_SIZE = 40
_TERMINAL = {"completed", "failed", "cancelled"}
HISTORY_SCHEMA = (
    """CREATE TABLE history_events (
        origin TEXT NOT NULL, task_id TEXT NOT NULL, item_id TEXT NOT NULL, attempt_id TEXT NOT NULL,
        PRIMARY KEY (origin, task_id, item_id, attempt_id)
    )""",
    """CREATE TABLE history (
        id INTEGER PRIMARY KEY AUTOINCREMENT, origin TEXT NOT NULL, task_id TEXT NOT NULL, item_id TEXT NOT NULL,
        attempt_id TEXT NOT NULL, title TEXT NOT NULL, url TEXT NOT NULL, media_type TEXT NOT NULL,
        format TEXT NOT NULL, requested TEXT NOT NULL, actual TEXT, output TEXT, size INTEGER,
        file_stamp TEXT, ended_at TEXT NOT NULL, status TEXT NOT NULL, error TEXT, partial INTEGER NOT NULL DEFAULT 0,
        playlist_title TEXT, position INTEGER,
        FOREIGN KEY (origin, task_id, item_id, attempt_id) REFERENCES history_events
    )""",
    "CREATE INDEX history_order ON history (ended_at DESC, id DESC)",
    "CREATE INDEX history_attempt ON history (origin, task_id, attempt_id)",
    """CREATE TABLE immediate_publications (
        task_id TEXT NOT NULL, item_id TEXT NOT NULL, attempt_id TEXT NOT NULL,
        metadata TEXT NOT NULL, proof TEXT NOT NULL, recorded_at TEXT NOT NULL,
        PRIMARY KEY (task_id, item_id, attempt_id)
    )""",
)


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="milliseconds")


def _label(value: str | None) -> str:
    return redact_technical_detail(value or "").replace("\n", " ").replace("\r", " ")[:250]


def _error(value: str | None) -> str | None:
    if not value:
        return None
    try:
        return ErrorCode(value).value
    except ValueError:
        return ErrorCode.UNKNOWN.value


def _format(value: str) -> str:
    return value.lower() if re.fullmatch(r"[a-zA-Z0-9]{1,12}", value) else ""


def _source(*urls: str) -> str:
    for url in urls:
        if url:
            try:
                return queue_url(url).url
            except (QueueError, InvalidMediaURL):
                continue
    return ""


@dataclass(frozen=True, slots=True)
class HistoryItem:
    origin: str
    task_id: str
    item_id: str
    attempt_id: str
    title: str
    url: str
    media_type: str
    format: str
    requested: str
    playlist_title: str = ""
    position: int | None = None

    @classmethod
    def from_request(cls, origin, task_id, item_id, attempt_id, title, request: DownloadRequest,
                     source_url="", *, playlist_title="", position=None):
        video = MediaType(request.media_type) is MediaType.VIDEO
        audio_format = request.audio_format.value
        format_name = ("mp4" if request.video_profile == "compatible_mp4" else "") if video else _format(audio_format)
        requested = _label(requested_quality(request).label) if video else audio_format.upper()
        options = request.options
        if options.bitrate_kbps is not None:
            requested += f" · {options.bitrate_kbps} kb/sn"
        if options.subtitle:
            source = "manuel" if options.subtitle.source.value == "manual" else "otomatik"
            mode = "gömülü" if options.subtitle_mode.value == "embed" else options.subtitle_mode.value.upper()
            requested += f" · {options.subtitle.language} {source} {mode}"
        if options.thumbnail:
            requested += " · küçük resim"
        if options.metadata:
            requested += " · meta veri"
        return cls(origin, task_id, item_id, attempt_id, _label(title) or ("Video" if video else "Ses"),
                   _source(request.url, source_url), MediaType(request.media_type).value, format_name, requested,
                   _label(playlist_title), position)

    @property
    def key(self) -> tuple[str, str, str, str]:
        return self.origin, self.task_id, self.item_id, self.attempt_id


def write_history(db, item: HistoryItem, status: str, *, proof: PublicationProof | None = None,
                  error=None, ended_at=None, legacy_output=None, partial=False) -> None:
    if status not in _TERMINAL or (status == "completed" and proof is None and not legacy_output):
        raise QueueError("Geçmiş sonucu doğrulanamadı.")
    if db.execute("INSERT INTO history_events VALUES (?,?,?,?) ON CONFLICT DO NOTHING", item.key).rowcount != 1:
        return
    output = proof.destination if proof is not None else legacy_output
    format_name = _format(Path(output).suffix.lstrip(".")) if output else item.format
    title = (_label(proof.title) or item.title) if proof else item.title
    actual = (_label(proof.actual_quality) or None) if proof else None
    companions = json.dumps([{"path": value.destination, "size": value.file_stamp[2]} for value in proof.side_outputs]) \
        if proof and proof.side_outputs else None
    db.execute("""INSERT INTO history (origin,task_id,item_id,attempt_id,title,url,media_type,format,requested,
                  actual,output,size,file_stamp,ended_at,status,error,partial,playlist_title,position,companions)
                  VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
               (*item.key, title, item.url, item.media_type, format_name, item.requested, actual,
                output, proof.file_stamp[2] if proof else None, json.dumps(proof.file_stamp) if proof else None,
                ended_at or _now(), status, _error(error), partial, item.playlist_title or None, item.position, companions))


def mark_partial(db, origin: str, task_id: str, attempt_id: str) -> None:
    db.execute("UPDATE history SET partial=1 WHERE origin=? AND task_id=? AND attempt_id=?",
               (origin, task_id, attempt_id))


def read_proof(value: str) -> PublicationProof:
    data = json.loads(value)
    return PublicationProof(data["destination"], tuple(data["directory_identity"]), tuple(data["file_stamp"]),
                            data["sha256"], data.get("title", ""), data.get("actual_quality", ""),
                            tuple(FileProof(item["destination"], tuple(item["directory_identity"]),
                                            tuple(item["file_stamp"]), item["sha256"])
                                  for item in data.get("side_outputs", ())))


def backfill_history(db) -> None:
    for task in db.execute("SELECT * FROM tasks").fetchall():
        rows = db.execute("""SELECT i.*,a.ended_at FROM items i LEFT JOIN attempts a ON a.id=i.attempt_id
                              WHERE i.task_id=? ORDER BY ordinal""", (task["id"],)).fetchall()
        states = {row["state"] for row in rows}
        partial = "completed" in states and len(states) > 1 and task["intent"] == "playlist"
        for row in rows:
            if row["state"] not in _TERMINAL or (row["state"] == "completed" and not row["output"]):
                continue
            request = decode_policy(row["url"], task["policy"])
            item = HistoryItem.from_request("queue", task["id"], row["id"], row["attempt_id"] or f"pending:{task['revision']}",
                                            row["title"], request, task["url"],
                                            playlist_title=task["title"] if task["intent"] == "playlist" else "",
                                            position=row["position"] if task["intent"] == "playlist" else None)
            write_history(db, item, row["state"], legacy_output=row["output"], error=row["error"],
                          ended_at=row["ended_at"] or task["updated_at"], partial=partial)
        if not rows and task["state"] in {"failed", "cancelled"}:
            item = HistoryItem.from_request("queue", task["id"], "", task["attempt_id"] or f"pending:{task['revision']}",
                                            task["title"], decode_policy(task["url"], task["policy"]))
            write_history(db, item, task["state"], error=task["error"], ended_at=task["updated_at"])


class Availability(str, Enum):
    NONE = "none"
    AVAILABLE = "available"
    MISSING = "missing"
    INACCESSIBLE = "inaccessible"
    CHANGED = "changed"
    UNVERIFIED = "unverified"


def file_availability(path: str | None, file_stamp: str | None) -> Availability:
    if not path:
        return Availability.NONE
    output = Path(path)
    if not output.is_absolute():
        return Availability.UNVERIFIED
    try:
        safe_path(output)
        value = output.stat(follow_symlinks=False)
        if not stat.S_ISREG(value.st_mode):
            return Availability.CHANGED
        with output.open("rb") as handle:
            opened = os.fstat(handle.fileno())
        if (opened.st_dev, opened.st_ino) != (value.st_dev, value.st_ino):
            return Availability.CHANGED
        actual = [value.st_dev, value.st_ino, value.st_size, value.st_mtime_ns]
        if file_stamp is None:
            return Availability.UNVERIFIED
        return Availability.AVAILABLE if actual == json.loads(file_stamp) else Availability.CHANGED
    except FileNotFoundError:
        return Availability.MISSING
    except OSError:
        return Availability.INACCESSIBLE
    except ValueError:
        return Availability.CHANGED


@dataclass(frozen=True, slots=True)
class HistoryPage:
    rows: tuple[dict, ...]
    offset: int
    more: bool


class HistoryService:
    def __init__(self, store: QueueStore):
        self.store = store

    def page(self, query="", status="", media="", offset=0, *, token=None) -> HistoryPage:
        token = token or CancellationToken()
        filters, parameters = [], []
        if query.strip():
            filters.append("(instr(fold(title), ?) > 0 OR instr(fold(url), ?) > 0)")
            parameters += [query.strip()[:4096].casefold()] * 2
        if status == "partial":
            filters.append("partial=1")
        elif status in _TERMINAL:
            filters.append("status=?")
            parameters.append(status)
        if media:
            filters.append("media_type=?" if media in {"video", "audio"} else "format=?")
            parameters.append(media)
        where = " WHERE " + " AND ".join(filters) if filters else ""
        offset = max(0, offset)
        with self.store._session() as db:
            db.create_function("fold", 1, str.casefold, deterministic=True)
            rows = db.execute(f"SELECT * FROM history{where} ORDER BY ended_at DESC,id DESC LIMIT ? OFFSET ?",
                              (*parameters, HISTORY_PAGE_SIZE + 1, offset)).fetchall()
        result = []
        for row in rows[:HISTORY_PAGE_SIZE]:
            token.check()
            value = dict(row)
            value["availability"] = file_availability(row["output"], row["file_stamp"])
            result.append(value)
        return HistoryPage(tuple(result), offset, len(rows) > HISTORY_PAGE_SIZE)

    def remove(self, record_id: int | None = None) -> None:
        with self.store._session(write=True) as db:
            if record_id is None:
                db.execute("DELETE FROM history")
            else:
                db.execute("DELETE FROM history WHERE id=?", (record_id,))

    def open_target(self, record_id: int, *, folder=False) -> Path:
        with self.store._session() as db:
            row = db.execute("SELECT output,file_stamp FROM history WHERE id=? AND status='completed'", (record_id,)).fetchone()
        if row is None or not row["output"]:
            raise QueueError("Kayıtlı dosya bulunamadı.")
        path = Path(row["output"])
        if folder:
            parent = path.parent
            if path.is_absolute():
                try:
                    safe_path(parent)
                    if parent.is_dir():
                        return parent
                except (OSError, ValueError):
                    pass
        elif file_availability(row["output"], row["file_stamp"]) is Availability.AVAILABLE:
            return path
        raise QueueError("Kayıtlı dosya veya klasör açılamıyor.")

    def check_immediate(self, item: HistoryItem) -> None:
        with self.store._session() as db:
            self._check_pending(db, item)

    def _check_pending(self, db, item: HistoryItem) -> None:
        if self._seen(db, item):
            raise QueueError("Bu deneme geçmişte zaten sonuçlandı.")
        if db.execute("""SELECT 1 FROM immediate_publications WHERE task_id=? AND item_id=? AND attempt_id!=?""",
                      item.key[1:]).fetchone():
            raise QueueError("Önceki yayımlama seti doğrulanmadı. Dosyalar korundu.")

    def prepare_immediate(self, item: HistoryItem, proof: PublicationProof) -> None:
        with self.store._session(write=True) as db:
            self._check_pending(db, item)
            db.execute("""INSERT INTO immediate_publications VALUES (?,?,?,?,?,?)
                          ON CONFLICT(task_id,item_id,attempt_id) DO UPDATE SET proof=excluded.proof""",
                       (*item.key[1:], json.dumps(asdict(item)), json.dumps(asdict(proof)), _now()))

    def finish_immediate(self, item: HistoryItem, result: DownloadResult) -> None:
        with self.store._session(write=True) as db:
            if self._seen(db, item):
                return
            row = db.execute("SELECT proof FROM immediate_publications WHERE (task_id,item_id,attempt_id)=(?,?,?)",
                             item.key[1:]).fetchone()
            if result.success:
                if not (row and result.output_validated and result.output_path):
                    raise QueueError("Tamamlanan dosyanın geçmiş kaydı doğrulanamadı.")
                proof = read_proof(row["proof"])
                if Path(proof.destination) != result.output_path or proof.sidecar_paths != result.sidecar_paths:
                    raise QueueError("Tamamlanan dosyanın geçmiş yolu eşleşmedi.")
                write_history(db, replace(item, title=_label(result.title) or item.title), "completed", proof=proof)
                db.execute("DELETE FROM immediate_publications WHERE (task_id,item_id,attempt_id)=(?,?,?)", item.key[1:])
            elif row is None:
                status = "cancelled" if result.error_code == ErrorCode.CANCELLED.value else "failed"
                write_history(db, replace(item, title=_label(result.title) or item.title), status, error=result.error_code)
            else:
                raise QueueError("Yayımlama sonucu belirsiz. Geçmiş kaydı doğrulama bekliyor.")

    @staticmethod
    def _seen(db, item):
        return db.execute("SELECT 1 FROM history_events WHERE (origin,task_id,item_id,attempt_id)=(?,?,?,?)",
                          item.key).fetchone() is not None

    def mark_immediate_partial(self, task_id: str, attempt_id: str) -> None:
        with self.store._session(write=True) as db:
            mark_partial(db, "immediate", task_id, attempt_id)

    def reconcile_immediate_owned(self, token: CancellationToken) -> None:
        with self.store._session() as db:
            rows = db.execute("SELECT * FROM immediate_publications").fetchall()
        for row in rows:
            token.check()
            proof = read_proof(row["proof"])
            if not proof.matches(Path(proof.destination).parent, token):
                continue
            item = HistoryItem(**json.loads(row["metadata"]))
            self.finish_immediate(item, DownloadResult(True, item.title, Path(proof.destination), output_validated=True,
                                                       sidecar_paths=proof.sidecar_paths))
