"""SQLite persistence and atomic job transitions."""

import secrets
import sqlite3
import sys
from collections.abc import Iterator
from contextlib import closing, contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import cast

from apps.api.contracts import Job, Submission

MIGRATIONS = (
    """
    CREATE TABLE snapshots (
        key TEXT PRIMARY KEY, source_id TEXT NOT NULL, analysis TEXT NOT NULL,
        architecture TEXT NOT NULL, evolution TEXT NOT NULL, created_at TEXT NOT NULL
    );
    CREATE TABLE jobs (
        id TEXT PRIMARY KEY, owner TEXT NOT NULL, url TEXT NOT NULL, revision TEXT,
        status TEXT NOT NULL CHECK (status IN ('queued','running','completed','failed','cancelled')),
        stage TEXT NOT NULL, progress INTEGER NOT NULL, created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL, error TEXT, cancel_requested INTEGER NOT NULL DEFAULT 0,
        cached INTEGER NOT NULL DEFAULT 0, snapshot_key TEXT REFERENCES snapshots(key)
    );
    CREATE INDEX jobs_owner ON jobs(owner, created_at);
    CREATE INDEX jobs_status ON jobs(status, created_at);
    """,
    """
    CREATE TABLE retention (
        key TEXT PRIMARY KEY REFERENCES snapshots(key) ON DELETE CASCADE,
        accessed_at TEXT NOT NULL, readers INTEGER NOT NULL DEFAULT 0 CHECK(readers >= 0)
    );
    INSERT INTO retention(key, accessed_at) SELECT key,created_at FROM snapshots;
    CREATE INDEX jobs_snapshot ON jobs(snapshot_key);
    CREATE INDEX snapshots_access ON retention(readers, accessed_at);
    CREATE INDEX snapshots_source ON snapshots(source_id);
    """,
)


class CapacityError(Exception):
    """A queue or storage limit was reached."""


class CacheMiss(Exception):
    """A worker needs to compute the snapshot before publishing."""


def timestamp() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


class Store:
    def __init__(self, root: Path) -> None:
        self.root = root.resolve()
        self.db = self.root / "repomentor.sqlite3"

    @contextmanager
    def connect(self) -> Iterator[sqlite3.Connection]:
        with closing(sqlite3.connect(self.db, timeout=10)) as conn, conn:
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA foreign_keys = ON")
            yield conn

    @contextmanager
    def service_lease(self) -> Iterator[None]:
        self.root.mkdir(parents=True, exist_ok=True)
        with (self.root / "service.lock").open("a+b") as lock:
            lock.seek(0)
            try:
                if sys.platform == "win32":
                    import msvcrt

                    msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl

                    fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError as error:
                raise RuntimeError(
                    "Another API process holds the repository data directory."
                ) from error
            yield

    def setup(self) -> None:
        self.root.mkdir(parents=True, exist_ok=True)
        sources = self.root / "sources"
        sources.mkdir(exist_ok=True)
        if sources.resolve() != sources:
            raise RuntimeError("The sources directory cannot be a link.")
        with self.connect() as conn:
            conn.execute("PRAGMA journal_mode = WAL")
            version = int(conn.execute("PRAGMA user_version").fetchone()[0])
            if version > len(MIGRATIONS):
                raise RuntimeError("Database schema is newer than this release.")
            for index in range(version, len(MIGRATIONS)):
                conn.executescript(
                    f"BEGIN IMMEDIATE; {MIGRATIONS[index]} PRAGMA user_version={index + 1}; COMMIT;"
                )
            # The singleton service lease guarantees no readers survived a restart.
            conn.execute("UPDATE retention SET readers=0 WHERE readers>0")
            conn.execute(
                """UPDATE jobs SET status=CASE WHEN cancel_requested THEN 'cancelled' ELSE 'failed' END,
                   stage=CASE WHEN cancel_requested THEN 'cancelled' ELSE 'interrupted' END,
                   error=CASE WHEN cancel_requested THEN NULL ELSE 'Server restarted before analysis completed.' END,
                   updated_at=?
                   WHERE status='running'""",
                (timestamp(),),
            )

    @staticmethod
    def view(row: sqlite3.Row) -> Job:
        return Job.model_validate({name: row[name] for name in Job.model_fields})

    def get(self, owner: str, job_id: str) -> sqlite3.Row | None:
        with self.connect() as conn:
            return cast(
                sqlite3.Row | None,
                conn.execute(
                    "SELECT * FROM jobs WHERE id=? AND owner=?", (job_id, owner)
                ).fetchone(),
            )

    def recent(self, owner: str) -> tuple[Job, ...]:
        with self.connect() as conn:
            rows = conn.execute(
                "SELECT * FROM jobs WHERE owner=? ORDER BY created_at DESC LIMIT 20",
                (owner,),
            )
            return tuple(map(self.view, rows))

    def submit(self, owner: str, request: Submission, limit: int) -> Job:
        with self.connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            active = conn.execute(
                """SELECT * FROM jobs WHERE owner=? AND url=? AND revision IS ?
                   AND status IN ('queued','running') AND cancel_requested=0""",
                (owner, request.url, request.revision),
            ).fetchone()
            if active:
                return self.view(active)
            size = conn.execute(
                "SELECT count(*) FROM jobs WHERE status IN ('queued','running')"
            ).fetchone()[0]
            owned = conn.execute(
                "SELECT count(*) FROM jobs WHERE owner=? AND status IN ('queued','running')",
                (owner,),
            ).fetchone()[0]
            if size >= limit or owned >= 2:
                raise CapacityError(
                    "Analysis queue is busy. Try again after an active job finishes."
                )
            job_id, now = secrets.token_hex(16), timestamp()
            conn.execute(
                """INSERT INTO jobs(id,owner,url,revision,status,stage,progress,created_at,updated_at)
                   VALUES (?,?,?,?,'queued','waiting',0,?,?)""",
                (job_id, owner, request.url, request.revision, now, now),
            )
            return self.view(conn.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone())

    def claim(self) -> str | None:
        with self.connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute(
                """SELECT pending.id FROM jobs AS pending WHERE pending.status='queued'
                   AND NOT EXISTS (
                       SELECT 1 FROM jobs AS active WHERE active.status='running'
                       AND active.url=pending.url AND active.revision IS pending.revision
                   )
                   ORDER BY pending.created_at,pending.id LIMIT 1"""
            ).fetchone()
            if row is None:
                return None
            job_id = str(row["id"])
            conn.execute(
                "UPDATE jobs SET status='running', stage='connecting', progress=6, updated_at=? WHERE id=?",
                (timestamp(), job_id),
            )
            return job_id

    def queue_depth(self) -> int:
        with self.connect() as conn:
            return int(
                conn.execute("SELECT count(*) FROM jobs WHERE status='queued'").fetchone()[0]
            )

    def worker_job(self, job_id: str) -> sqlite3.Row:
        with self.connect() as conn:
            row = conn.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone()
        if row is None:
            raise RuntimeError("Analysis job disappeared.")
        return cast(sqlite3.Row, row)

    def progress(self, job_id: str, stage: str, percent: int) -> None:
        with self.connect() as conn:
            conn.execute(
                """UPDATE jobs SET stage=?, progress=?, updated_at=?
                   WHERE id=? AND status='running' AND cancel_requested=0""",
                (stage, percent, timestamp(), job_id),
            )

    def cancel(self, job_id: str, owner: str) -> None:
        with self.connect() as conn:
            conn.execute(
                """UPDATE jobs SET cancel_requested=1,
                   status=CASE WHEN status='queued' THEN 'cancelled' ELSE status END,
                   stage=CASE WHEN status='queued' THEN 'cancelled' ELSE 'cancelling' END,
                   updated_at=? WHERE id=? AND owner=? AND status IN ('queued','running')""",
                (timestamp(), job_id, owner),
            )

    def stop(self, job_id: str, error: str) -> None:
        with self.connect() as conn:
            conn.execute(
                """UPDATE jobs SET status=CASE WHEN cancel_requested THEN 'cancelled' ELSE 'failed' END,
                   stage=CASE WHEN cancel_requested THEN 'cancelled' ELSE 'failed' END,
                   error=CASE WHEN cancel_requested THEN NULL ELSE ? END, updated_at=?
                   WHERE id=? AND status='running'""",
                (error, timestamp(), job_id),
            )

    @contextmanager
    def pin(self, owner: str, job_id: str) -> Iterator[sqlite3.Row | None]:
        """Prevent eviction while a request uses the snapshot or its source files."""
        with self.connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute(
                "SELECT snapshot_key,url,stage FROM jobs WHERE owner=? AND id=?",
                (owner, job_id),
            ).fetchone()
            if row and row["snapshot_key"]:
                conn.execute(
                    "UPDATE retention SET readers=readers+1, accessed_at=? WHERE key=?",
                    (timestamp(), row[0]),
                )
        try:
            yield row
        finally:
            if row and row["snapshot_key"]:
                with self.connect() as conn:
                    conn.execute("UPDATE retention SET readers=readers-1 WHERE key=?", (row[0],))

    def source_id(self, key: str) -> str | None:
        with self.connect() as conn:
            row = conn.execute("SELECT source_id FROM snapshots WHERE key=?", (key,)).fetchone()
            return str(row[0]) if row else None

    @staticmethod
    def _reserve_space(conn: sqlite3.Connection, limit: int) -> list[str]:
        count = conn.execute("SELECT count(*) FROM snapshots").fetchone()[0]
        needed = count - limit + 1
        if needed <= 0:
            return []
        rows = conn.execute(
            """SELECT key,source_id FROM snapshots s JOIN retention USING(key) WHERE readers=0
               AND NOT EXISTS (SELECT 1 FROM jobs WHERE status IN ('queued','running')
                   AND (id=s.source_id OR snapshot_key=s.key))
               ORDER BY accessed_at,created_at,key LIMIT ?""",
            (needed,),
        ).fetchall()
        if len(rows) < needed:
            raise CapacityError("All available snapshot slots are busy. Retry shortly.")
        for row in rows:
            conn.execute(
                """UPDATE jobs SET snapshot_key=NULL, status='failed', stage='expired',
                   error='Snapshot expired to free space. Submit the repository again.',
                   updated_at=? WHERE snapshot_key=?""",
                (timestamp(), row["key"]),
            )
            conn.execute("DELETE FROM snapshots WHERE key=?", (row["key"],))
        return [row["source_id"] for row in rows]

    def snapshot(self, key: str) -> sqlite3.Row | None:
        with self.connect() as conn:
            return cast(
                sqlite3.Row | None,
                conn.execute("SELECT * FROM snapshots WHERE key=?", (key,)).fetchone(),
            )

    def complete(
        self,
        job_id: str,
        key: str,
        snapshot: tuple[str, str, str, str] | None,
        limit: int,
        retired: list[str] | None = None,
    ) -> bool:
        """Publish the snapshot and its ready job in the same transaction."""
        with self.connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            job = conn.execute(
                "SELECT status,cancel_requested FROM jobs WHERE id=?", (job_id,)
            ).fetchone()
            if not job or job["status"] != "running" or job["cancel_requested"]:
                return False
            existing = conn.execute(
                """SELECT source_id, readers FROM snapshots
                   JOIN retention USING(key) WHERE key=?""",
                (key,),
            ).fetchone()
            if existing is None:
                if snapshot is None:
                    raise CacheMiss
                evicted = self._reserve_space(conn, limit)
                if retired is not None:
                    retired.extend(evicted)
                now = timestamp()
                conn.execute(
                    "INSERT INTO snapshots VALUES (?,?,?,?,?,?)",
                    (key, *snapshot, now),
                )
            elif not (self.root / "sources" / existing[0] / "repo").exists():
                if snapshot is None:
                    raise CacheMiss
                if existing["readers"]:
                    raise CapacityError("Snapshot source repair is busy. Retry shortly.")
                if retired is not None:
                    retired.append(existing[0])
                conn.execute(
                    """UPDATE snapshots SET source_id=?,analysis=?,architecture=?,evolution=?
                       WHERE key=?""",
                    (*snapshot, key),
                )
                existing = None
            conn.execute(
                """INSERT INTO retention(key, accessed_at) VALUES (?,?)
                   ON CONFLICT(key) DO UPDATE SET accessed_at=excluded.accessed_at""",
                (key, timestamp()),
            )
            conn.execute(
                """UPDATE jobs SET status='completed', stage='ready', progress=100,
                   cached=?, snapshot_key=?, updated_at=? WHERE id=?""",
                (int(existing is not None), key, timestamp(), job_id),
            )
            return existing is None

    def protected(self, source_id: str, *, retry: bool = False) -> bool:
        with self.connect() as conn:
            row = conn.execute(
                """SELECT 1 FROM snapshots WHERE source_id=?
                   UNION ALL SELECT 1 FROM jobs WHERE id=?
                   AND (status='queued' OR (status='running' AND NOT ?)) LIMIT 1""",
                (source_id, source_id, retry),
            ).fetchone()
            return row is not None

    def known_job(self, job_id: str) -> bool:
        with self.connect() as conn:
            return conn.execute("SELECT 1 FROM jobs WHERE id=?", (job_id,)).fetchone() is not None
