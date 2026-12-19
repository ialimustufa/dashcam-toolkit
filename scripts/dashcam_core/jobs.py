"""Durable local jobs. A detached supervisor owns exactly one CLI subprocess tree."""

import argparse
import json
import os
import shutil
import signal
import sqlite3
import subprocess
import sys
import tempfile
import time
import uuid
from contextlib import contextmanager
from pathlib import Path

ARCHIVE = {"index", "wrapped", "trip-memory", "sunset", "postcard"}
COMMANDS = ARCHIVE | {"trips", "moment", "film", "social", "trails", "sheet", "replay", "nearmiss"}
ENTRY = Path(__file__).resolve().parents[1] / "dashcam.py"
ACTIVE = "DASHCAM_JOB_CONTEXT"
PARTIAL = 3  # A usable album was saved, but one or both requested films are missing.
SCHEMA = """
CREATE TABLE IF NOT EXISTS tasks (
 id INTEGER PRIMARY KEY, command TEXT NOT NULL, args TEXT NOT NULL, cwd TEXT NOT NULL,
 status TEXT NOT NULL, attempt INTEGER NOT NULL DEFAULT 1, percent INTEGER NOT NULL DEFAULT 0,
 message TEXT NOT NULL DEFAULT '', output TEXT, scratch TEXT, updated REAL NOT NULL, exit_code INTEGER
);
CREATE TABLE IF NOT EXISTS stages (
 job INTEGER, name TEXT, files TEXT, PRIMARY KEY(job, name)
);
"""
PUBLIC = "id,command,status,attempt,percent,message,output,updated,exit_code"


@contextmanager
def _connection(root):
    db = sqlite3.connect(str(root / "jobs.sqlite3"), timeout=10)
    db.row_factory = sqlite3.Row
    try:
        with db:
            yield db
    finally:
        db.close()


@contextmanager
def _active():
    root, job, attempt = json.loads(os.environ[ACTIVE])
    with _connection(Path(root)) as db:
        db.execute("BEGIN IMMEDIATE")
        row = db.execute("SELECT status,attempt FROM tasks WHERE id=?", (job,)).fetchone()
        if not row or row["status"] != "running" or row["attempt"] != attempt:
            raise SystemExit(130)
        yield db, job


def is_active():
    """Whether this command is running under a background supervisor."""
    return ACTIVE in os.environ


def progress(percent, message):
    """Report coarse milestones without changing foreground CLI output."""
    if not is_active():
        return
    with _active() as (db, job):
        db.execute(
            "UPDATE tasks SET percent=max(percent,?),message=?,updated=? WHERE id=?",
            (min(99, int(percent)), message, time.time(), job),
        )


def destination(target):
    """Remember the first export directory, even if normal collision checks suggest a sibling."""
    if not is_active():
        return target
    with _active() as (db, job):
        row = db.execute("SELECT output FROM tasks WHERE id=?", (job,)).fetchone()
        if row["output"]:
            return Path(row["output"])
        path = target.expanduser().resolve()
        # Two parallel submissions can both have observed the same empty default folder.
        while db.execute(
            "SELECT 1 FROM tasks WHERE output=? AND status IN ('running','cancelling')", (str(path),)
        ).fetchone() or (path.exists() and (not path.is_dir() or any(path.iterdir()))):
            path = path.with_name(f"{path.name}-{job}")
        db.execute("UPDATE tasks SET output=? WHERE id=?", (str(path), job))
        return path


@contextmanager
def workspace(out_dir, prefix=".render-"):
    """Use a normal temporary directory in the foreground and stable scratch files across resumes."""
    if not is_active():
        with tempfile.TemporaryDirectory(dir=out_dir, prefix=prefix) as name:
            yield name
        return
    root = json.loads(os.environ[ACTIVE])[0]
    with _active() as (db, job):
        db.execute("UPDATE tasks SET scratch=coalesce(scratch,?) WHERE id=?", (uuid.uuid4().hex, job))
        token = db.execute("SELECT scratch FROM tasks WHERE id=?", (job,)).fetchone()["scratch"]
    work = Path(root) / "work" / uuid.UUID(token).hex / prefix
    work.mkdir(parents=True, exist_ok=True, mode=0o700)
    yield str(work)


def _cleanup(root, token):
    if token:
        shutil.rmtree(root / "work" / uuid.UUID(token).hex, ignore_errors=True)


def _fingerprint(files):
    result = []
    for path in files:
        try:
            stat = path.stat()
        except FileNotFoundError:
            return None
        if not stat.st_size:
            return None
        result.append((str(path), stat.st_size, stat.st_mtime_ns))
    return json.dumps(result) if result else None


@contextmanager
def stage(name, *files):
    """Skip a completed export step only when all of its files are still intact."""
    if not is_active():
        yield True
        return
    with _active() as (db, job):
        row = db.execute("SELECT files FROM stages WHERE job=? AND name=?", (job, name)).fetchone()
        reuse = row and _fingerprint(files) == row["files"]
        if not reuse:
            db.execute("DELETE FROM stages WHERE job=? AND name=?", (job, name))
    if reuse:
        yield False
        return
    yield True
    stamp = _fingerprint(files)
    if stamp:
        with _active() as (db, job):
            db.execute("INSERT OR REPLACE INTO stages VALUES(?,?,?)", (job, name, stamp))


def _log(root, job, attempt):
    return root / "logs" / f"{job}-{attempt}.log"


def _finish(db, job, attempt, code, message):
    with db:
        db.execute(
            """UPDATE tasks SET status=CASE WHEN status='cancelling' THEN 'cancelled'
                      WHEN ?=0 THEN 'succeeded'
                      WHEN command='trip-memory' AND ?=? THEN 'partial' ELSE 'failed' END,
               percent=CASE WHEN ?=0 AND status='running' THEN 100 ELSE percent END,
               message=CASE WHEN status='cancelling' THEN 'Cancelled' ELSE ? END,
               exit_code=?, updated=? WHERE id=? AND attempt=? AND status IN ('queued','running','cancelling')""",
            (code, code, PARTIAL, code, message, code, time.time(), job, attempt),
        )


def _stop(child):
    """Signal only the process group this supervisor just created, never a PID read from disk."""
    if os.name == "nt":
        subprocess.run(["taskkill", "/PID", str(child.pid), "/T", "/F"], check=False)
    else:
        try:
            os.killpg(child.pid, signal.SIGTERM)
            try:
                child.wait(timeout=3)
            except subprocess.TimeoutExpired:
                pass
            os.killpg(child.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
    child.wait()


def _worker(root, job, attempt):
    with _connection(root) as db:
        with db:
            claimed = db.execute(
                """UPDATE tasks SET status='running', updated=?,message='Starting',percent=1
                   WHERE id=? AND attempt=? AND status='queued'""",
                (time.time(), job, attempt),
            )
        if not claimed.rowcount:
            return
        task = db.execute("SELECT * FROM tasks WHERE id=?", (job,)).fetchone()
        child = None
        try:
            args = json.loads(task["args"])
            if not args or args[0] not in COMMANDS:
                raise ValueError("Unsupported job command")
            env = dict(os.environ, PYTHONUNBUFFERED="1")
            env[ACTIVE] = json.dumps([str(root), job, attempt])
            with _log(root, job, attempt).open("ab") as log:
                child = subprocess.Popen(
                    [sys.executable, str(ENTRY), *args],
                    cwd=task["cwd"],
                    env=env,
                    stdin=subprocess.DEVNULL,
                    stdout=log,
                    stderr=subprocess.STDOUT,
                    start_new_session=os.name != "nt",
                )
            heartbeat = time.monotonic()
            while child.poll() is None:
                row = db.execute("SELECT status,attempt FROM tasks WHERE id=?", (job,)).fetchone()
                if row["status"] != "running" or row["attempt"] != attempt:
                    _stop(child)
                    break
                if time.monotonic() - heartbeat > 5:
                    with db:
                        db.execute(
                            "UPDATE tasks SET updated=? WHERE id=? AND attempt=?",
                            (time.time(), job, attempt),
                        )
                    heartbeat = time.monotonic()
                time.sleep(0.2)
            code = child.wait()
            message = "Complete"
            if task["command"] == "trip-memory" and code == PARTIAL:
                message = "Album saved. Check film warnings, reconnect originals if needed and resume."
            elif code:
                with _log(root, job, attempt).open("rb") as log:
                    log.seek(max(0, log.seek(0, os.SEEK_END) - 2048))
                    tail = log.read().decode("utf-8", "replace").strip().splitlines()
                detail = tail[-1][-240:] if tail else "See job log."
                message = f"Exit {code}. {detail}"
            _finish(db, job, attempt, code, message)
            completed = db.execute(
                "SELECT scratch FROM tasks WHERE id=? AND attempt=? AND status='succeeded'", (job, attempt)
            ).fetchone()
            if completed:
                _cleanup(root, completed["scratch"])
        except (ValueError, OSError, sqlite3.Error, subprocess.SubprocessError) as exc:
            if child is not None and child.poll() is None:
                _stop(child)
            _finish(db, job, attempt, 1, str(exc))


def _start(root, db, job, attempt):
    try:
        with _log(root, job, attempt).open("ab") as log:
            subprocess.Popen(
                [sys.executable, str(Path(__file__).resolve()), str(root), str(job), str(attempt)],
                stdin=subprocess.DEVNULL,
                stdout=log,
                stderr=subprocess.STDOUT,
                start_new_session=os.name != "nt",
                creationflags=subprocess.DETACHED_PROCESS if os.name == "nt" else 0,
            )
    except OSError as exc:
        _finish(db, job, attempt, 1, str(exc))
        raise


def _dispatch(a, root, db):
    db.executescript(SCHEMA)
    job = getattr(a, "id", None)
    launch = False
    with db:
        # Recover after reboot or an abruptly killed supervisor. A stale attempt cannot claim a new run.
        db.execute(
            """UPDATE tasks SET status='interrupted',message='Supervisor stopped'
               WHERE status IN ('running','queued','cancelling') AND updated<?""",
            (time.time() - 90,),
        )
        if a.action == "submit":
            args = list(a.args)
            if not args or args[0] not in COMMANDS:
                raise ValueError("Submit an export or index command. See jobs submit --help.")
            if args[0] in ARCHIVE and not any(s == "--memory" or s.startswith("--memory=") for s in args):
                args[1:1] = ["--memory", str(root.parent)]
            job = db.execute(
                "INSERT INTO tasks(command,args,cwd,status,updated) VALUES (?,?,?,'queued',?)",
                (args[0], json.dumps(args), os.getcwd(), time.time()),
            ).lastrowid
            launch = True
        elif a.action in ("retry", "resume"):
            reset = db.execute(
                """UPDATE tasks SET status='queued',attempt=attempt+1,updated=?,percent=0,
                   exit_code=NULL,message='',output=CASE WHEN ? THEN NULL ELSE output END
                   WHERE id=? AND status IN ('failed','cancelled','interrupted','partial')""",
                (time.time(), a.action == "retry", job),
            )
            if not reset.rowcount:
                raise ValueError("Choose a partial, failed, cancelled or interrupted job")
            if a.action == "retry":
                scratch = db.execute("SELECT scratch FROM tasks WHERE id=?", (job,)).fetchone()["scratch"]
                db.execute("UPDATE tasks SET scratch=NULL WHERE id=?", (job,))
                db.execute("DELETE FROM stages WHERE job=?", (job,))
            launch = True
        elif a.action == "cancel":
            db.execute(
                """UPDATE tasks SET status=CASE WHEN status='queued' THEN 'cancelled' ELSE 'cancelling' END,
                   updated=?, message='Cancellation requested' WHERE id=? AND status IN ('queued','running')""",
                (time.time(), job),
            )
        if job is not None:
            row = db.execute(f"SELECT {PUBLIC} FROM tasks WHERE id=?", (job,)).fetchone()
            if not row:
                raise ValueError(f"Unknown job {job}")
            rows = [row]
        else:
            rows = db.execute(f"SELECT {PUBLIC} FROM tasks ORDER BY id DESC LIMIT 100").fetchall()
    if launch:
        if a.action == "retry":
            _cleanup(root, scratch)
        _start(root, db, job, rows[0]["attempt"])
    return [dict(r, log=str(_log(root, r["id"], r["attempt"]))) for r in rows]


def run(a):
    try:
        root = a.memory.expanduser().resolve() / "jobs"
        root.mkdir(parents=True, exist_ok=True, mode=0o700)
        (root / "logs").mkdir(exist_ok=True, mode=0o700)
        if not (root / ".dashcam-output").exists():
            (root / ".dashcam-output").touch()
        with _connection(root) as db:
            result = _dispatch(a, root, db)
    except (sqlite3.Error, OSError, ValueError) as exc:
        print(f"Jobs error: {exc}", file=sys.stderr)
        return 1
    if a.json:
        print(json.dumps(result if a.action == "list" else result[0], indent=2))
    elif not result:
        print("No jobs yet.")
    else:
        for row in result:
            print(
                f"#{row['id']}  {row['command']}  {row['status']}  {row['percent']}%  "
                f"attempt {row['attempt']}  {row['message']}"
            )
            if a.action != "list":
                print(f"Log: {row['log']}")
                if row["output"]:
                    print(f"Output: {row['output']}")
    return 0


def register(sub):
    parser = sub.add_parser("jobs", help="run local exports in the background and manage attempts")
    parser.set_defaults(func=run)
    parser.add_argument(
        "--memory",
        type=Path,
        default=Path.home() / "dashcam-memory",
        help="local queue and archive folder (default ~/dashcam-memory)",
    )
    parser.add_argument("--json", action="store_true", help="print machine-readable job records")
    actions = parser.add_subparsers(dest="action", required=True)
    for name, description in (
        ("submit", "start an export or index the archive in the background"),
        ("list", "show the last 100 jobs"),
        ("status", "inspect progress and find the log"),
        ("cancel", "stop a running job and its encoders"),
        ("resume", "continue an interrupted or failed export from its last checkpoint"),
        ("retry", "restart a stopped job without reusing export checkpoints"),
    ):
        action = actions.add_parser(name, help=description)
        action.add_argument("--memory", type=Path, default=argparse.SUPPRESS)
        action.add_argument("--json", action="store_true", default=argparse.SUPPRESS)
        if name == "submit":
            action.add_argument(
                "args",
                nargs=argparse.REMAINDER,
                help="command and options. Commands include " + ", ".join(sorted(COMMANDS)),
            )
        elif name != "list":
            action.add_argument("id", type=int, help="job number from jobs list")


if __name__ == "__main__":
    _worker(Path(sys.argv[1]), int(sys.argv[2]), int(sys.argv[3]))
