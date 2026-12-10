r"""Back up the database and uploaded files, verify the copy, and delete backups older than the retention period.

  .\.venv\Scripts\python.exe scripts\backup.py                  # back up to backups\ (next to backend\)
  .\.venv\Scripts\python.exe scripts\backup.py --dest D:\interviewai-backups
  .\.venv\Scripts\python.exe scripts\backup.py --list           # show existing backups

Each run writes one folder, backups\<UTC time>\, holding:
  database.sqlite3 (SQLite, copied with SQLite's online backup API, then integrity-checked) or
  database.dump    (PostgreSQL, `pg_dump --format=custom`; pg_dump must be installed and on PATH),
  storage.zip      (uploaded CVs, study material and report PDFs, tested after writing),
  manifest.json    (time, sizes and SHA-256 of each file).
Backups older than BACKUP_RETENTION_DAYS (default 14) are deleted; the Privacy Policy states this period,
so run the script every day (Task Scheduler or cron). Backups hold personal data: keep the folder private,
and copy it off the server.

Restore (stop the API first):
  SQLite:      copy database.sqlite3 over the file named in DATABASE_URL.
  PostgreSQL:  pg_restore --clean --if-exists --no-owner -d <database URL> database.dump
  Files:       extract storage.zip into STORAGE_DIR.
"""
import argparse
import hashlib
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import zipfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import unquote, urlparse

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from app.config import settings  # noqa: E402

STAMP = "%Y%m%dT%H%M%SZ"


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def sqlite_path(url: str) -> Path:
    path = url.split("///", 1)[1]
    return Path(path) if Path(path).is_absolute() else (ROOT / path).resolve()  # as app/database.py resolves it


def backup_sqlite(url: str, target: Path) -> None:
    source = sqlite_path(url)
    if not source.exists():
        sys.exit(f"Database file not found: {source}")
    with sqlite3.connect(f"file:{source.as_posix()}?mode=ro", uri=True) as src, sqlite3.connect(target) as dst:
        src.backup(dst)  # consistent copy even while the app is writing
    with sqlite3.connect(target) as check:
        result = check.execute("PRAGMA integrity_check").fetchone()[0]
    if result != "ok":
        sys.exit(f"The SQLite copy failed its integrity check: {result}")


def backup_postgres(url: str, target: Path) -> None:
    pg_dump = shutil.which("pg_dump")
    if not pg_dump:
        sys.exit("pg_dump was not found. Install the PostgreSQL client tools, or in Docker run:\n"
                 "  docker compose exec -T db pg_dump -U <user> -d <database> --format=custom > database.dump")
    parsed = urlparse(url.replace("postgresql+psycopg://", "postgresql://"))
    env = {**os.environ, "PGPASSWORD": unquote(parsed.password or "")}
    command = [pg_dump, "--format=custom", "--no-owner", f"--file={target}", "-h", parsed.hostname or "localhost",
               "-p", str(parsed.port or 5432), "-U", unquote(parsed.username or ""), (parsed.path or "/").lstrip("/")]
    done = subprocess.run(command, env=env, capture_output=True, text=True)
    if done.returncode != 0:
        sys.exit(f"pg_dump failed: {done.stderr.strip()}")


def backup_storage(target: Path) -> int:
    storage = Path(settings.storage_dir)
    count = 0
    with zipfile.ZipFile(target, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for path in sorted(storage.rglob("*")):
            if path.is_file():
                archive.write(path, path.relative_to(storage).as_posix())
                count += 1
    with zipfile.ZipFile(target) as archive:
        broken = archive.testzip()
    if broken:
        sys.exit(f"The file archive is damaged at {broken}")
    return count


def prune(dest: Path, keep_days: int, current: Path) -> list[str]:
    cutoff = datetime.now(timezone.utc) - timedelta(days=keep_days)
    removed = []
    for folder in dest.iterdir():
        try:
            made = datetime.strptime(folder.name, STAMP).replace(tzinfo=timezone.utc)
        except ValueError:
            continue  # not one of ours
        if folder != current and made < cutoff:
            shutil.rmtree(folder)
            removed.append(folder.name)
    return removed


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--dest", type=Path, default=ROOT / "backups")
    parser.add_argument("--keep-days", type=int, default=settings.backup_retention_days)
    parser.add_argument("--list", action="store_true")
    args = parser.parse_args()
    dest = args.dest.resolve()
    if args.list:
        for manifest in sorted(dest.glob("*/manifest.json")):
            info = json.loads(manifest.read_text(encoding="utf-8"))
            size = sum(f["bytes"] for f in info["files"].values()) / 1e6
            print(f"{manifest.parent.name}  {info['database']}  {info['uploaded_files']} files  {size:.1f} MB")
        return
    dest.mkdir(parents=True, exist_ok=True)
    folder = dest / datetime.now(timezone.utc).strftime(STAMP)
    folder.mkdir()
    try:
        url = settings.database_url
        if url.startswith("sqlite"):
            kind, db_file = "sqlite", folder / "database.sqlite3"
            backup_sqlite(url, db_file)
        elif url.startswith("postgresql"):
            kind, db_file = "postgresql", folder / "database.dump"
            backup_postgres(url, db_file)
        else:
            sys.exit(f"Unsupported DATABASE_URL scheme: {url.split(':', 1)[0]}")
        uploaded = backup_storage(folder / "storage.zip")
    except BaseException:
        shutil.rmtree(folder, ignore_errors=True)  # never leave a half-written backup that looks complete
        raise
    files = {p.name: {"bytes": p.stat().st_size, "sha256": sha256(p)} for p in sorted(folder.iterdir())}
    manifest = {"created_at": datetime.now(timezone.utc).isoformat(), "database": kind, "uploaded_files": uploaded,
                "app": settings.app_name, "files": files}
    (folder / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    removed = prune(dest, args.keep_days, folder)
    total = sum(f["bytes"] for f in files.values()) / 1e6
    print(f"Backup written to {folder} ({kind}, {uploaded} uploaded files, {total:.1f} MB)")
    if removed:
        print(f"Deleted {len(removed)} backup(s) older than {args.keep_days} days: {', '.join(removed)}")


if __name__ == "__main__":
    main()
