"""
Online Backup & Restore utility for ROBO DIGITAL COMPUTERS - Service Management System.

Uses SQLite's online backup API (sqlite3.Connection.backup) so backups are
100% consistent even while the server is running and staff are entering data.
Packages db.sqlite3, .env, and media/ into a single timestamped ZIP archive
that can be copied to a USB drive / cloud before changing or reinstalling Windows.
"""

import argparse
import json
import shutil
import socket
import sqlite3
import tempfile
import zipfile
from datetime import datetime
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
CONFIG_DIR = PROJECT_ROOT / "config"
DB_PATH = CONFIG_DIR / "db.sqlite3"
ENV_PATH = CONFIG_DIR / ".env"
MEDIA_DIR = CONFIG_DIR / "media"
BACKUPS_DIR = PROJECT_ROOT / "backups"


def read_env_map() -> dict[str, str]:
    """Read key=value pairs from config/.env without external dependencies."""
    env_map: dict[str, str] = {}
    if not ENV_PATH.exists():
        return env_map
    for raw_line in ENV_PATH.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, val = line.split("=", 1)
        env_map[key.strip()] = val.strip()
    return env_map


def get_configured_port() -> int:
    raw = read_env_map().get("SERVER_PORT", "8000")
    try:
        port = int(raw)
        return port if 1 <= port <= 65535 else 8000
    except ValueError:
        return 8000


def get_extra_backup_dir() -> Path | None:
    raw = read_env_map().get("BACKUP_EXTRA_DIR", "").strip().strip('"')
    return Path(raw) if raw else None


def is_port_in_use(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.5)
        return s.connect_ex(("127.0.0.1", port)) == 0


def create_backup(output_dir: Path, prune_keep: int = 0) -> tuple[Path, Path | None]:
    """Create a consistent ZIP backup of db.sqlite3, .env, and media/."""
    if not DB_PATH.exists():
        raise FileNotFoundError(f"Database file not found: {DB_PATH}")

    output_dir.mkdir(parents=True, exist_ok=True)
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    zip_path = output_dir / f"robo_backup_{timestamp}.zip"

    with tempfile.TemporaryDirectory() as tmp_dir:
        tmp_db = Path(tmp_dir) / "db.sqlite3"

        # Use SQLite online backup API so live writes never corrupt the backup
        src_conn = sqlite3.connect(str(DB_PATH), timeout=30)
        dst_conn = sqlite3.connect(str(tmp_db))
        try:
            src_conn.execute("PRAGMA wal_checkpoint(PASSIVE);")
            src_conn.backup(dst_conn)
            integrity = dst_conn.execute("PRAGMA integrity_check;").fetchone()
            if not integrity or integrity[0] != "ok":
                raise RuntimeError(f"SQLite integrity check failed: {integrity}")
        finally:
            dst_conn.close()
            src_conn.close()

        manifest = {
            "created_at": datetime.now().isoformat(timespec="seconds"),
            "db_size_bytes": tmp_db.stat().st_size,
            "includes_env": ENV_PATH.exists(),
            "includes_media": MEDIA_DIR.exists(),
        }

        with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            zf.write(tmp_db, arcname="db.sqlite3")
            if ENV_PATH.exists():
                zf.write(ENV_PATH, arcname=".env")
            if MEDIA_DIR.exists():
                for file_path in MEDIA_DIR.rglob("*"):
                    if file_path.is_file():
                        rel = file_path.relative_to(CONFIG_DIR)
                        zf.write(file_path, arcname=rel.as_posix())
            zf.writestr("backup_manifest.json", json.dumps(manifest, indent=2))

    if prune_keep > 0:
        backups = sorted(output_dir.glob("robo_backup_*.zip"), key=lambda p: p.stat().st_mtime, reverse=True)
        for old_zip in backups[prune_keep:]:
            try:
                old_zip.unlink()
            except OSError:
                pass

    extra_copied: Path | None = None
    extra_dir = get_extra_backup_dir()
    if extra_dir and extra_dir.resolve() != output_dir.resolve():
        try:
            extra_dir.mkdir(parents=True, exist_ok=True)
            extra_target = extra_dir / zip_path.name
            shutil.copy2(zip_path, extra_target)
            extra_copied = extra_target
        except OSError as exc:
            print(f"[Warning] Could not copy backup to secondary folder '{extra_dir}': {exc}")

    return zip_path, extra_copied


def restore_backup(zip_path: Path, force_env: bool = False, port: int | None = None) -> None:
    """Restore db.sqlite3, .env, and media/ from a backup ZIP archive."""
    if port is None:
        port = get_configured_port()
    if not zip_path.exists():
        raise FileNotFoundError(f"Backup archive not found: {zip_path}")

    if is_port_in_use(port):
        raise RuntimeError(
            f"Server appears to be running on port {port}. "
            "Please run ROBO_Stop.bat before restoring a backup."
        )

    with zipfile.ZipFile(zip_path, "r") as zf:
        names = set(zf.namelist())
        if "db.sqlite3" not in names:
            raise ValueError("Invalid backup archive: 'db.sqlite3' is missing.")

        # Safety backup of existing non-empty database before overwriting
        if DB_PATH.exists() and DB_PATH.stat().st_size > 0:
            pre_restore, _ = create_backup(BACKUPS_DIR, prune_keep=0)
            print(f"Created safety pre-restore backup: {pre_restore}")

        with tempfile.TemporaryDirectory() as tmp_dir:
            tmp_root = Path(tmp_dir)
            zf.extractall(tmp_root)

            restored_db = tmp_root / "db.sqlite3"
            conn = sqlite3.connect(str(restored_db))
            try:
                integrity = conn.execute("PRAGMA integrity_check;").fetchone()
                if not integrity or integrity[0] != "ok":
                    raise RuntimeError(f"Backup database integrity check failed: {integrity}")
            finally:
                conn.close()

            # Remove stale SQLite WAL/SHM files before replacing db.sqlite3
            for suffix in ("-wal", "-shm", "-journal"):
                sidecar = Path(f"{DB_PATH}{suffix}")
                if sidecar.exists():
                    sidecar.unlink()

            shutil.copy2(restored_db, DB_PATH)

            extracted_env = tmp_root / ".env"
            if extracted_env.exists() and (force_env or not ENV_PATH.exists()):
                shutil.copy2(extracted_env, ENV_PATH)

            extracted_media = tmp_root / "media"
            if extracted_media.exists():
                shutil.copytree(extracted_media, MEDIA_DIR, dirs_exist_ok=True)


def list_backups(output_dir: Path) -> list[Path]:
    if not output_dir.exists():
        return []
    return sorted(output_dir.glob("robo_backup_*.zip"), key=lambda p: p.stat().st_mtime, reverse=True)


def main() -> int:
    parser = argparse.ArgumentParser(description="Backup and restore ROBO Service Management data")
    sub = parser.add_subparsers(dest="command", required=True)

    p_backup = sub.add_parser("backup", help="Create a backup ZIP archive")
    p_backup.add_argument("--output-dir", type=Path, default=BACKUPS_DIR, help="Directory to store backups")
    p_backup.add_argument("--prune", type=int, default=0, help="Keep only the N newest backups (0 = keep all)")

    p_restore = sub.add_parser("restore", help="Restore data from a backup ZIP archive")
    p_restore.add_argument("archive", nargs="?", type=Path, help="Path to backup ZIP file")
    p_restore.add_argument("--latest", action="store_true", help="Restore the newest backup in backups/")
    p_restore.add_argument("--overwrite-env", action="store_true", help="Also overwrite config/.env from backup")

    sub.add_parser("list", help="List available backup archives")

    args = parser.parse_args()

    if args.command == "backup":
        zip_path, extra_path = create_backup(args.output_dir, prune_keep=args.prune)
        size_kb = zip_path.stat().st_size / 1024
        print(f"Backup created successfully: {zip_path} ({size_kb:.1f} KB)")
        if extra_path:
            print(f"Secondary backup saved to: {extra_path}")
        return 0

    if args.command == "list":
        backups = list_backups(BACKUPS_DIR)
        if not backups:
            print(f"No backups found in {BACKUPS_DIR}")
            return 0
        for idx, b in enumerate(backups, start=1):
            size_kb = b.stat().st_size / 1024
            print(f"{idx}. {b.name} ({size_kb:.1f} KB)")
        return 0

    if args.command == "restore":
        target = args.archive
        if args.latest or target is None:
            backups = list_backups(BACKUPS_DIR)
            if not backups:
                print(f"No backups found in {BACKUPS_DIR}")
                return 1
            if target is None and not args.latest:
                print("Available backups:")
                for idx, b in enumerate(backups, start=1):
                    print(f"  {idx}. {b.name}")
                choice = input("Enter backup number to restore (or press Enter to cancel): ").strip()
                if not choice:
                    print("Restore cancelled.")
                    return 0
                try:
                    idx = int(choice) - 1
                    if idx < 0 or idx >= len(backups):
                        print(f"[ERROR] Invalid selection '{choice}'. Enter a number between 1 and {len(backups)}.")
                        return 1
                    target = backups[idx]
                except ValueError:
                    print(f"[ERROR] Invalid selection '{choice}'.")
                    return 1
            else:
                target = backups[0]

        try:
            restore_backup(target, force_env=args.overwrite_env)
        except (FileNotFoundError, ValueError, RuntimeError) as exc:
            print(f"[ERROR] {exc}")
            return 1
        print(f"Restore completed successfully from: {target}")
        return 0

    return 1


if __name__ == "__main__":
    raise SystemExit(main())

