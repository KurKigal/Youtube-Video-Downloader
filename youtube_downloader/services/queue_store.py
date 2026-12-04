from __future__ import annotations

from collections import defaultdict
from contextlib import contextmanager
from dataclasses import asdict, replace
from datetime import UTC, datetime
import json
import os
from pathlib import Path
import sqlite3
from uuid import uuid4

from youtube_downloader.core.download_queue import (
    ACTIVE, RETRYABLE, QueueAddition, QueueEntry, QueueError, QueueItem, QueueTask, TaskState,
    decode_policy, encode_policy, queue_url, require_transition,
)
from youtube_downloader.core.errors import ErrorCode, redact_technical_detail
from youtube_downloader.core.models import DownloadResult
from youtube_downloader.core.operation import CancellationToken
from youtube_downloader.core.urls import URLIntent
from .artifacts import PublicationProof
from .component_store import safe_path
from .history import HISTORY_SCHEMA, HistoryItem, HistoryService, backfill_history, mark_partial, read_proof, write_history


_SCHEMA_VERSION = 3
_ACTIVE_SQL = "('analyzing', 'downloading', 'processing')"
_SCHEMA = (
    """CREATE TABLE tasks (
        id TEXT PRIMARY KEY, title TEXT NOT NULL, url TEXT NOT NULL, intent TEXT NOT NULL,
        policy TEXT NOT NULL, position INTEGER NOT NULL, state TEXT NOT NULL,
        revision INTEGER NOT NULL DEFAULT 0, attempt_id TEXT, created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL, error TEXT
    )""",
    """CREATE TABLE attempts (
        id TEXT PRIMARY KEY, task_id TEXT NOT NULL REFERENCES tasks(id) ON DELETE CASCADE,
        revision INTEGER NOT NULL, started_at TEXT NOT NULL, ended_at TEXT, outcome TEXT,
        UNIQUE (task_id, revision)
    )""",
    """CREATE TABLE items (
        id TEXT PRIMARY KEY, task_id TEXT NOT NULL REFERENCES tasks(id) ON DELETE CASCADE,
        ordinal INTEGER NOT NULL, position INTEGER NOT NULL, url TEXT NOT NULL, title TEXT NOT NULL,
        unavailable INTEGER NOT NULL, state TEXT NOT NULL, attempt_id TEXT REFERENCES attempts(id),
        output TEXT, error TEXT, UNIQUE (task_id, ordinal)
    )""",
    """CREATE TABLE publications (
        item_id TEXT PRIMARY KEY REFERENCES items(id) ON DELETE CASCADE,
        attempt_id TEXT NOT NULL REFERENCES attempts(id) ON DELETE CASCADE, proof TEXT NOT NULL
    )""",
    f"CREATE UNIQUE INDEX one_active_task ON tasks ((1)) WHERE state IN {_ACTIVE_SQL}",
    f"CREATE UNIQUE INDEX one_active_item ON items (task_id) WHERE state IN {_ACTIVE_SQL}",
)


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="milliseconds")


def _title(value: str) -> str:
    return redact_technical_detail(value).replace("\n", " ").replace("\r", " ")[:250]


def _error_code(code: str | None) -> str:
    try:
        return ErrorCode(code).value
    except (ValueError, TypeError):
        return ErrorCode.UNKNOWN.value


def _item(row: sqlite3.Row) -> QueueItem:
    return QueueItem(row["id"], QueueEntry(row["position"], row["url"], row["title"], bool(row["unavailable"])),
                     TaskState(row["state"]), Path(row["output"]) if row["output"] else None, row["error"])


class QueueStore:
    """Short-lived SQLite connections and an OS-held execution lease."""

    def __init__(self, path: Path):
        self.path = Path(os.path.abspath(path))

    @contextmanager
    def runner(self):
        path = self.path.with_name(self.path.name + ".runner.lock")
        safe_path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a+b") as handle:
            try:
                if os.name == "nt":
                    import msvcrt
                    handle.seek(0)
                    msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError as exc:
                raise QueueError("Başka bir uygulama penceresi motoru kullanıyor.") from exc
            yield

    @contextmanager
    def _session(self, *, write: bool = False):
        connection = None
        try:
            safe_path(self.path)
            self.path.parent.mkdir(parents=True, exist_ok=True)
            connection = sqlite3.connect(self.path, timeout=0.25, isolation_level=None)
            connection.row_factory = sqlite3.Row
            connection.execute("PRAGMA foreign_keys = ON")
            self._migrate(connection)
            connection.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            yield connection
            connection.commit()
        except (sqlite3.Error, OSError) as exc:
            code = getattr(exc, "sqlite_errorcode", 0) & 255
            if code in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED):
                message = "Kuyruk veritabanı kilitli. Biraz sonra yeniden deneyin."
            else:
                message = "Kuyruk veritabanı okunamadı veya güncellenemedi. Dosyalar korundu."
            raise QueueError(message) from exc
        finally:
            if connection is not None:
                connection.close()  # Closing rolls back uncommitted work on any exception.

    @staticmethod
    def _migrate(connection: sqlite3.Connection) -> None:
        version = connection.execute("PRAGMA user_version").fetchone()[0]
        if version == _SCHEMA_VERSION:
            return
        connection.execute("BEGIN IMMEDIATE")
        version = connection.execute("PRAGMA user_version").fetchone()[0]
        if version == _SCHEMA_VERSION:
            connection.commit()
            return
        if version == 0 and not connection.execute("SELECT 1 FROM sqlite_master WHERE name NOT LIKE 'sqlite_%'").fetchone():
            for statement in _SCHEMA:
                connection.execute(statement)
        elif version not in {1, 2}:
            raise QueueError("Kuyruk veritabanı şeması bu sürümle uyumlu değil.")
        if version < 2:
            for statement in HISTORY_SCHEMA:
                connection.execute(statement)
        connection.execute("ALTER TABLE history ADD COLUMN companions TEXT")
        if version == 1:
            backfill_history(connection)
        connection.execute(f"PRAGMA user_version = {_SCHEMA_VERSION}")
        connection.commit()

    @staticmethod
    def _task(row, items=(), uncertain=False) -> QueueTask:
        return QueueTask(row["id"], row["title"], URLIntent(row["intent"]),
                         decode_policy(row["url"], row["policy"]), TaskState(row["state"]),
                         row["revision"], row["attempt_id"], tuple(items), uncertain, row["error"])

    def snapshot(self) -> tuple[QueueTask, ...]:
        with self._session() as db:
            children = defaultdict(list)
            for row in db.execute("SELECT * FROM items ORDER BY task_id, ordinal"):
                children[row["task_id"]].append(_item(row))
            pending = {row[0] for row in db.execute("""SELECT task_id FROM items LEFT JOIN publications ON item_id=items.id
                                                      WHERE item_id IS NOT NULL OR (state='interrupted' AND error='invalid_output')""")}
            return tuple(self._task(row, children[row["id"]], row["id"] in pending)
                         for row in db.execute("SELECT * FROM tasks ORDER BY position, id"))

    @staticmethod
    def _insert_items(db, task_id, entries):
        for ordinal, entry in enumerate(entries, 1):
            url = ""
            if entry.url and not entry.unavailable:
                media = queue_url(entry.url)
                if media.intent is not URLIntent.VIDEO:
                    raise QueueError("Alt öğe tek bir videoya ait olmalıdır.")
                url = media.url
            db.execute("INSERT INTO items VALUES (?, ?, ?, ?, ?, ?, ?, 'queued', NULL, NULL, NULL)",
                       (uuid4().hex, task_id, ordinal, entry.position, url, _title(entry.title),
                        entry.unavailable or not url))

    def add(self, additions: tuple[QueueAddition, ...]) -> None:
        if not additions:
            raise QueueError("Kuyruğa eklenecek bağlantı bulunamadı.")
        with self._session(write=True) as db:
            start = db.execute("SELECT COALESCE(MAX(position), 0) FROM tasks").fetchone()[0]
            for order, addition in enumerate(additions, start + 1):
                media = queue_url(addition.request.url)
                policy = encode_policy(addition.request)
                title = _title(addition.title) or media.video_id or media.playlist_id or "Canlı yayın"
                task_id, stamp = uuid4().hex, _now()
                db.execute("""INSERT INTO tasks (id,title,url,intent,policy,position,state,created_at,updated_at)
                              VALUES (?,?,?,?,?,?,'queued',?,?)""",
                           (task_id, title, media.url, media.intent.value, policy, order, stamp, stamp))
                self._insert_items(db, task_id, addition.entries)

    @staticmethod
    def _row(db, task_id):
        row = db.execute("SELECT * FROM tasks WHERE id = ?", (task_id,)).fetchone()
        if row is None:
            raise QueueError("Kuyruk görevi artık yok.")
        return row

    @staticmethod
    def _owned(db, task):
        row = QueueStore._row(db, task.id)
        if (row["attempt_id"] != task.attempt_id or row["revision"] != task.revision
                or TaskState(row["state"]) not in ACTIVE):
            raise QueueError("Kuyruk denemesi artık geçerli değil.")
        return row

    @staticmethod
    def _state(db, row, following, error=None):
        require_transition(TaskState(row["state"]), following)
        stamp = _now()
        db.execute("UPDATE tasks SET state=?, updated_at=?, error=? WHERE id=?",
                   (following.value, stamp, error, row["id"]))
        if (following not in ACTIVE and following is not TaskState.QUEUED and row["attempt_id"]
                and TaskState(row["state"]) in ACTIVE | {TaskState.INTERRUPTED}):
            db.execute("UPDATE attempts SET ended_at=?, outcome=? WHERE id=?",
                       (stamp, following.value, row["attempt_id"]))

    def move(self, task_id: str, delta: int) -> None:
        if delta not in (-1, 1):
            raise QueueError("Kuyruk sırası geçersiz.")
        with self._session(write=True) as db:
            rows = list(db.execute("SELECT * FROM tasks WHERE state='queued' ORDER BY position, id"))
            offset = next((i for i, row in enumerate(rows) if row["id"] == task_id), None)
            if offset is not None and 0 <= offset + delta < len(rows):
                first, other = rows[offset], rows[offset + delta]
                db.executemany("UPDATE tasks SET position=?, updated_at=? WHERE id=?",
                               ((other["position"], _now(), first["id"]), (first["position"], _now(), other["id"])))

    def cancel_pending(self, task_id: str) -> None:
        with self._session(write=True) as db:
            row = self._row(db, task_id)
            if TaskState(row["state"]) is not TaskState.QUEUED:
                raise QueueError("Yalnızca bekleyen görev kuyruktan iptal edilebilir.")
            self._state(db, row, TaskState.CANCELLED)
            task = self._task(row)
            attempt = f"pending:{uuid4().hex}"
            skipped = db.execute("SELECT * FROM items WHERE task_id=? AND state='queued'", (task_id,)).fetchall()
            self._cancel_history(db, task, attempt, skipped)
            db.execute("UPDATE items SET state='cancelled' WHERE task_id=? AND state='queued'", (task_id,))

    def remove(self, task_id: str | None = None) -> None:
        with self._session(write=True) as db:
            if task_id is None:
                db.execute("DELETE FROM tasks WHERE state='completed'")
            elif TaskState(self._row(db, task_id)["state"]) not in ACTIVE:
                db.execute("DELETE FROM tasks WHERE id=?", (task_id,))
            else:
                raise QueueError("Etkin görev kaldırılamaz.")

    def retry(self, task_id: str) -> None:
        with self._session(write=True) as db:
            row = self._row(db, task_id)
            if TaskState(row["state"]) not in RETRYABLE:
                raise QueueError("Görev yeniden denemeye uygun değil.")
            if db.execute("""SELECT 1 FROM items LEFT JOIN publications ON items.id=item_id WHERE task_id=?
                             AND (item_id IS NOT NULL OR (state='interrupted' AND error='invalid_output'))""",
                          (task_id,)).fetchone():
                raise QueueError("Önceki çıktı doğrulanamadı. Kurtarmayı denetleyin veya kaydı kaldırın.")
            self._state(db, row, TaskState.QUEUED)
            db.execute("UPDATE items SET state='queued', error=NULL WHERE task_id=? AND state!='completed'", (task_id,))

    def claim(self, task_id: str | None, browser: str | None) -> QueueTask | None:
        with self._session(write=True) as db:
            if db.execute(f"SELECT 1 FROM tasks WHERE state IN {_ACTIVE_SQL}").fetchone():
                raise QueueError("Bir kuyruk görevi zaten etkin.")
            if task_id is None:
                row = db.execute("SELECT * FROM tasks WHERE state='queued' ORDER BY position, id LIMIT 1").fetchone()
            else:
                row = self._row(db, task_id)
                require_transition(TaskState(row["state"]), TaskState.ANALYZING)
            if row is None:
                return None
            items = [_item(child) for child in db.execute("SELECT * FROM items WHERE task_id=? ORDER BY ordinal", (row["id"],))]
            task = self._task(row, items)
            if task.request.browser_cookies and task.request.browser_cookies != browser:
                raise QueueError("Kuyruk görevi için kayıtlı tarayıcı seçimini açıkça seçip tekrar başlatın.")
            attempt, revision = uuid4().hex, task.revision + 1
            db.execute("INSERT INTO attempts (id,task_id,revision,started_at) VALUES (?,?,?,?)",
                       (attempt, task.id, revision, _now()))
            db.execute("UPDATE tasks SET attempt_id=?,revision=? WHERE id=?", (attempt, revision, task.id))
            self._state(db, row, TaskState.ANALYZING)
            return replace(task, state=TaskState.ANALYZING, attempt_id=attempt, revision=revision)

    def expand(self, task: QueueTask, title: str, entries: tuple[QueueEntry, ...]) -> tuple[QueueItem, ...]:
        with self._session(write=True) as db:
            row = self._owned(db, task)
            if TaskState(row["state"]) is not TaskState.ANALYZING or row["title"] != task.title:
                raise QueueError("Görev çözümlemesi artık geçerli değil.")
            if db.execute("SELECT 1 FROM items WHERE task_id=?", (task.id,)).fetchone():
                raise QueueError("Mevcut oynatma listesi seçimi değiştirilemez.")
            if not entries:
                raise QueueError("Görevde indirilebilecek öğe bulunamadı.")
            self._insert_items(db, task.id, entries)
            db.execute("UPDATE tasks SET title=?,updated_at=? WHERE id=?", (_title(title) or task.title, _now(), task.id))
            return tuple(_item(item) for item in db.execute("SELECT * FROM items WHERE task_id=? ORDER BY ordinal", (task.id,)))

    def begin_item(self, task: QueueTask, item_id: str) -> None:
        with self._session(write=True) as db:
            row = self._owned(db, task)
            if db.execute("UPDATE items SET state='downloading', attempt_id=? WHERE task_id=? AND id=? AND state='queued'",
                          (task.attempt_id, task.id, item_id)).rowcount != 1:
                raise QueueError("Kuyruk öğesi artık indirilebilir değil.")
            if row["state"] != TaskState.DOWNLOADING.value:
                self._state(db, row, TaskState.DOWNLOADING)

    @staticmethod
    def _owned_item(db, task, item_id):
        item = db.execute("SELECT * FROM items WHERE id=? AND task_id=?", (item_id, task.id)).fetchone()
        if (item is None or item["attempt_id"] != task.attempt_id
                or item["state"] not in (TaskState.DOWNLOADING.value, TaskState.PROCESSING.value)):
            raise QueueError("Kuyruk öğesi denemesi artık geçerli değil.")
        return item

    def processing(self, task: QueueTask, item_id: str) -> None:
        with self._session(write=True) as db:
            row = self._owned(db, task)
            self._owned_item(db, task, item_id)
            if row["state"] != TaskState.PROCESSING.value:
                self._state(db, row, TaskState.PROCESSING)
            db.execute("UPDATE items SET state='processing' WHERE id=?", (item_id,))

    def prepare_publication(self, task: QueueTask, item_id: str, proof: PublicationProof) -> None:
        if Path(proof.destination).parent != task.request.output_dir:
            raise QueueError("Çıktı kuyruk görevinin kayıt dizininde değil.")
        with self._session(write=True) as db:
            row = self._owned(db, task)
            self._owned_item(db, task, item_id)
            if row["state"] != TaskState.PROCESSING.value:
                self._state(db, row, TaskState.PROCESSING)
            if db.execute("""INSERT INTO publications VALUES (?,?,?) ON CONFLICT(item_id)
                             DO UPDATE SET proof=excluded.proof WHERE publications.attempt_id=excluded.attempt_id""",
                          (item_id, task.attempt_id, json.dumps(asdict(proof)))).rowcount != 1:
                raise QueueError("Önceki yayımlama kaydı çözümlenmedi.")

    def finish_item(self, task: QueueTask, item_id: str, result: DownloadResult) -> TaskState:
        with self._session(write=True) as db:
            row = self._owned(db, task)
            item = self._owned_item(db, task, item_id)
            intent = db.execute("SELECT proof FROM publications WHERE item_id=? AND attempt_id=?",
                                (item_id, task.attempt_id)).fetchone()
            output, error, proof = None, None, None
            if result.success and result.output_validated and result.output_path and intent:
                proof = read_proof(intent["proof"])
                output = proof.destination
                if Path(output) != result.output_path or proof.sidecar_paths != result.sidecar_paths:
                    raise QueueError("Yayımlanan dosya kuyruk kaydıyla eşleşmedi.")
                state = TaskState.COMPLETED
                db.execute("DELETE FROM publications WHERE item_id=?", (item_id,))
            elif intent or result.success:
                state = TaskState.INTERRUPTED
                error = ErrorCode.INVALID_OUTPUT.value
            else:
                error = _error_code(result.error_code)
                state = TaskState.CANCELLED if error == ErrorCode.CANCELLED.value else TaskState.FAILED
            title = _title(result.title) if result.success else ""
            db.execute("UPDATE items SET state=?,output=?,error=?,title=COALESCE(NULLIF(?,''),title) WHERE id=?",
                       (state.value, output, error, title, item_id))
            if title and task.intent is URLIntent.VIDEO:
                db.execute("UPDATE tasks SET title=? WHERE id=?", (title, task.id))
            if state is not TaskState.INTERRUPTED:
                entry = self._history_item(task, item, task.attempt_id, title, playlist_title=row["title"])
                write_history(db, entry, state.value, proof=proof, error=error)
            return state

    @staticmethod
    def _history_item(task, row, attempt_id, title="", *, playlist_title=""):
        request = replace(task.request, url=row["url"]) if row else task.request
        playlist = task.intent is URLIntent.PLAYLIST
        return HistoryItem.from_request("queue", task.id, row["id"] if row else "", attempt_id,
                                        title or (row["title"] if row else task.title), request, task.request.url,
                                        playlist_title=(playlist_title or task.title) if playlist else "",
                                        position=row["position"] if row and playlist else None)

    def _cancel_history(self, db, task, attempt_id, skipped):
        if not skipped and not db.execute("SELECT 1 FROM items WHERE task_id=?", (task.id,)).fetchone():
            skipped = (None,)
        for item in skipped:
            write_history(db, self._history_item(task, item, attempt_id), "cancelled", error=ErrorCode.CANCELLED.value)
        self._mark_partial(db, task, attempt_id)

    @staticmethod
    def _mark_partial(db, task, attempt_id):
        if task.intent is not URLIntent.PLAYLIST:
            return
        states = {row[0] for row in db.execute("SELECT state FROM items WHERE task_id=?", (task.id,))}
        if "completed" in states and len(states) > 1:
            mark_partial(db, "queue", task.id, attempt_id)

    def finish(self, task: QueueTask, *, cancelled=False, error=None, interrupted=False) -> TaskState:
        with self._session(write=True) as db:
            row = self._owned(db, task)
            if interrupted:
                db.execute(f"UPDATE items SET state='interrupted' WHERE task_id=? AND state IN {_ACTIVE_SQL}", (task.id,))
            elif cancelled:
                skipped = db.execute("SELECT * FROM items WHERE task_id=? AND state='queued'", (task.id,)).fetchall()
                self._cancel_history(db, replace(task, title=row["title"]), task.attempt_id, skipped)
                db.execute("UPDATE items SET state='cancelled',attempt_id=? WHERE task_id=? AND state='queued'",
                           (task.attempt_id, task.id))
            states = {TaskState(item[0]) for item in db.execute("SELECT state FROM items WHERE task_id=?", (task.id,))}
            if interrupted or TaskState.INTERRUPTED in states:
                following = TaskState.INTERRUPTED
            elif states == {TaskState.COMPLETED}:
                following = TaskState.COMPLETED
            elif error or TaskState.FAILED in states:
                following = TaskState.FAILED
                if not error:
                    first = db.execute("SELECT error FROM items WHERE task_id=? AND state='failed' ORDER BY ordinal", (task.id,)).fetchone()
                    error = first[0]
            elif cancelled or TaskState.CANCELLED in states:
                following = TaskState.CANCELLED
            else:
                raise QueueError("Etkin öğeler tamamlanmadan görev bitirilemez.")
            self._state(db, row, following, _error_code(error) if error else None)
            if following is TaskState.FAILED and not states:
                write_history(db, self._history_item(task, None, task.attempt_id), "failed", error=error)
            self._mark_partial(db, task, task.attempt_id)
            return following

    def recover(self, token: CancellationToken) -> None:
        with self.runner():
            self.reconcile_owned(token)
            HistoryService(self).reconcile_immediate_owned(token)

    def reconcile_owned(self, token: CancellationToken) -> None:
        """Reconcile only while the caller owns the OS execution lease."""
        token.check()
        with self._session(write=True) as db:
            for row in db.execute(f"SELECT * FROM tasks WHERE state IN {_ACTIVE_SQL}").fetchall():
                self._state(db, row, TaskState.INTERRUPTED)
                db.execute(f"UPDATE items SET state='interrupted' WHERE task_id=? AND state IN {_ACTIVE_SQL}", (row["id"],))
            pending = db.execute("""SELECT p.*,t.id AS task_id,t.url,t.policy FROM publications p JOIN items i
                                    ON p.item_id=i.id AND p.attempt_id=i.attempt_id JOIN tasks t ON t.id=i.task_id
                                    AND t.attempt_id=p.attempt_id WHERE t.state='interrupted' AND i.state='interrupted'""").fetchall()
        for row in pending:
            token.check()
            proof = read_proof(row["proof"])
            if proof.matches(decode_policy(row["url"], row["policy"]).output_dir, token):
                with self._session(write=True) as db:
                    item = db.execute("SELECT * FROM items WHERE id=?", (row["item_id"],)).fetchone()
                    if db.execute("""UPDATE items SET state='completed',output=?,error=NULL
                                     WHERE id=? AND attempt_id=? AND state='interrupted'""",
                                  (proof.destination, row["item_id"], row["attempt_id"])).rowcount:
                        task = self._task(self._row(db, row["task_id"]))
                        write_history(db, self._history_item(task, item, row["attempt_id"]), "completed", proof=proof)
                        self._mark_partial(db, task, row["attempt_id"])
                        db.execute("DELETE FROM publications WHERE item_id=? AND attempt_id=?", (row["item_id"], row["attempt_id"]))
        with self._session(write=True) as db:
            for row in db.execute("""SELECT * FROM tasks t WHERE state='interrupted'
                                     AND EXISTS (SELECT 1 FROM items WHERE task_id=t.id)
                                     AND NOT EXISTS (SELECT 1 FROM items WHERE task_id=t.id AND state!='completed')""").fetchall():
                self._state(db, row, TaskState.COMPLETED)
