"""
Server launcher for ROBO DIGITAL COMPUTERS - Service Management System.

Supports foreground mode (console output) and background mode (silent via pythonw.exe
with output logged to logs/server.log). Automatically binds to 0.0.0.0 so all devices
on the local network (LAN/Wi-Fi) can connect via the host machine's IP address.
"""

import argparse
import atexit
import os
import socket
import sqlite3
import subprocess
import sys
from datetime import datetime
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = Path(__file__).resolve().parent
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from backup_restore import (  # noqa: E402
    BACKUPS_DIR,
    DB_PATH,
    ENV_PATH,
    get_configured_port,
    is_port_in_use,
    list_backups,
    read_env_map,
    restore_backup,
)

CONFIG_DIR = PROJECT_ROOT / "config"
LOGS_DIR = PROJECT_ROOT / "logs"
PID_FILE = LOGS_DIR / "server.pid"
LOG_FILE = LOGS_DIR / "server.log"
MAX_LOG_BYTES = 5 * 1024 * 1024


def get_lan_ips() -> list[str]:
    """Return likely LAN IPv4 addresses of this machine without external dependencies."""
    ips = set()
    try:
        hostname = socket.gethostname()
        for info in socket.getaddrinfo(hostname, None, socket.AF_INET):
            ip = info[4][0]
            if not ip.startswith("127.") and not ip.startswith("169.254."):
                ips.add(ip)
    except OSError:
        pass

    # Fallback: determine primary outbound interface IP without sending packets
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("10.255.255.255", 1))
            ip = s.getsockname()[0]
            if not ip.startswith("127.") and not ip.startswith("169.254."):
                ips.add(ip)
    except OSError:
        pass

    return sorted(ips)


def checkpoint_sqlite_wal() -> None:
    """Flush SQLite WAL frames into db.sqlite3 on shutdown."""
    if not DB_PATH.exists():
        return
    try:
        conn = sqlite3.connect(str(DB_PATH), timeout=5)
        try:
            conn.execute("PRAGMA wal_checkpoint(TRUNCATE);")
        finally:
            conn.close()
    except sqlite3.Error:
        pass


def setup_logging(background: bool) -> None:
    """Configure log rotation and redirect stdout/stderr when running headless."""
    LOGS_DIR.mkdir(parents=True, exist_ok=True)
    if LOG_FILE.exists() and LOG_FILE.stat().st_size > MAX_LOG_BYTES:
        archived = LOGS_DIR / f"server_{datetime.now().strftime('%Y%m%d_%H%M%S')}.log"
        LOG_FILE.replace(archived)

    if background:
        log_stream = open(LOG_FILE, "a", encoding="utf-8", buffering=1)
        sys.stdout = log_stream
        sys.stderr = log_stream
        print(f"\n=== Server started at {datetime.now().isoformat(timespec='seconds')} (PID {os.getpid()}) ===")


def write_pid_file() -> None:
    """Record current process PID and clean it up on graceful exit."""
    LOGS_DIR.mkdir(parents=True, exist_ok=True)
    PID_FILE.write_text(str(os.getpid()), encoding="utf-8")

    def _cleanup():
        checkpoint_sqlite_wal()
        try:
            if PID_FILE.exists() and PID_FILE.read_text(encoding="utf-8").strip() == str(os.getpid()):
                PID_FILE.unlink()
        except OSError:
            pass

    atexit.register(_cleanup)


def _format_display_url(host: str, port: int) -> str:
    return f"http://{host}" if port == 80 else f"http://{host}:{port}"


def print_access_urls(port: int) -> None:
    """Display local and LAN URLs for accessing the website."""
    configured_ip = read_env_map().get("SERVER_LAN_IP", "").strip()
    hostname = socket.gethostname()
    lan_ips = get_lan_ips()
    if configured_ip and configured_ip not in lan_ips:
        lan_ips.insert(0, configured_ip)

    print("=================================================================")
    print("  ROBO DIGITAL COMPUTERS - Service Management System")
    print("=================================================================")
    print(f"  This PC        : {_format_display_url('127.0.0.1', port)}")
    if lan_ips:
        for ip in lan_ips:
            print(f"  Office LAN IP  : {_format_display_url(ip, port)}")
    else:
        print(f"  Office LAN IP  : {_format_display_url('<THIS-PC-IP>', port)}  (check with 'ipconfig')")
    if hostname:
        print(f"  Office PC Name : {_format_display_url(hostname, port)}")
    print("  Data stored    : config\\db.sqlite3")
    print("=================================================================")


def auto_restore_if_missing(port: int) -> None:
    """Restore the latest backup automatically if db.sqlite3 is missing or empty."""
    db_missing = not DB_PATH.exists() or DB_PATH.stat().st_size == 0
    if not db_missing:
        return

    backups = list_backups(BACKUPS_DIR)
    if not backups:
        return

    latest = backups[0]
    print(f"Database not found. Auto-restoring from latest backup: {latest.name}")
    restore_backup(latest, force_env=not ENV_PATH.exists(), port=port)
    print("Auto-restore completed successfully.")


def _is_robo_server_pid(pid: int) -> bool:
    """Verify that a PID from server.pid is a python/pythonw process from this installation."""
    if os.name == "nt":
        try:
            import ctypes

            PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
            kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
            handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, int(pid))
            if not handle:
                return False
            try:
                buf = ctypes.create_unicode_buffer(1024)
                size = ctypes.c_ulong(len(buf))
                if not kernel32.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(size)):
                    return False
                exe = Path(buf.value).resolve()
            finally:
                kernel32.CloseHandle(handle)

            if exe.name.lower() not in {"python.exe", "pythonw.exe"}:
                return False
            allowed_dirs = {
                (PROJECT_ROOT / "env" / "Scripts").resolve(),
                Path(sys.executable).resolve().parent,
                Path(getattr(sys, "_base_executable", sys.executable)).resolve().parent,
            }
            return exe.parent in allowed_dirs
        except Exception:
            return False
    return True


def _terminate_pid(pid: int) -> tuple[bool, bool, str]:
    """Terminate a process by PID. Returns (stopped, access_denied, message)."""
    if os.name == "nt":
        import ctypes

        PROCESS_TERMINATE = 0x0001
        SYNCHRONIZE = 0x00100000
        ERROR_ACCESS_DENIED = 5
        ERROR_INVALID_PARAMETER = 87

        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        handle = kernel32.OpenProcess(PROCESS_TERMINATE | SYNCHRONIZE, False, int(pid))
        if not handle:
            err = ctypes.get_last_error()
            if err == ERROR_ACCESS_DENIED:
                return False, True, "Access is denied."
            if err == ERROR_INVALID_PARAMETER:
                return True, False, ""
            return False, False, f"WinError {err}"
        try:
            if not kernel32.TerminateProcess(handle, 1):
                err = ctypes.get_last_error()
                return False, err == ERROR_ACCESS_DENIED, f"WinError {err}"
            kernel32.WaitForSingleObject(handle, 3000)
            return True, False, ""
        finally:
            kernel32.CloseHandle(handle)

    import signal

    try:
        os.kill(pid, signal.SIGTERM)
        return True, False, ""
    except PermissionError:
        return False, True, "Permission denied."
    except ProcessLookupError:
        return True, False, ""
    except OSError as exc:
        return False, False, str(exc)


def stop_running_server(port: int) -> int:
    """Stop any background server process (by verified PID file or listening on port) and checkpoint WAL."""
    try:
        subprocess.run(
            ["schtasks", "/End", "/TN", "ROBO_Service_Management_Server"],
            capture_output=True,
            text=True,
            timeout=5,
        )
    except (OSError, subprocess.SubprocessError):
        pass

    pids_to_kill: set[int] = set()
    if PID_FILE.exists():
        try:
            pid = int(PID_FILE.read_text(encoding="utf-8").strip())
            if _is_robo_server_pid(pid):
                pids_to_kill.add(pid)
        except (OSError, ValueError):
            pass

    try:
        out = subprocess.check_output(["netstat", "-ano", "-p", "TCP"], text=True, stderr=subprocess.DEVNULL, timeout=5)
        port_str = str(port)
        for line in out.splitlines():
            parts = line.split()
            if len(parts) >= 5 and parts[3].upper() == "LISTENING" and parts[1].rsplit(":", 1)[-1] == port_str:
                try:
                    pids_to_kill.add(int(parts[4]))
                except ValueError:
                    pass
    except (OSError, subprocess.SubprocessError):
        pass

    pids_to_kill.discard(os.getpid())
    failed_access = False
    if not pids_to_kill:
        print(f"No server process found running on port {port}.")
    else:
        for pid in sorted(pids_to_kill):
            stopped, access_denied, err_text = _terminate_pid(pid)
            if stopped:
                print(f"Stopped server process (PID {pid}).")
            else:
                if access_denied:
                    failed_access = True
                if err_text:
                    print(f"Could not stop PID {pid}: {err_text}")

    if failed_access or is_port_in_use(port):
        print(f"[ERROR] Server is still running on port {port}. Administrator privileges may be required.")
        return 1

    checkpoint_sqlite_wal()
    try:
        if PID_FILE.exists():
            PID_FILE.unlink()
    except OSError:
        pass
    return 0


def main() -> int:
    default_port = int(os.getenv("ROBO_PORT", str(get_configured_port())))
    parser = argparse.ArgumentParser(description="Launch ROBO Service Management Server")
    parser.add_argument("--port", type=int, default=default_port, help="TCP port to listen on (default from .env or 8000)")
    parser.add_argument("--background", action="store_true", help="Run silently and log to logs/server.log")
    parser.add_argument("--show-urls", action="store_true", help="Only print access URLs and exit")
    parser.add_argument("--stop", action="store_true", help="Stop the running background server and exit")
    args = parser.parse_args()

    if args.stop:
        return stop_running_server(args.port)

    if args.show_urls:
        print_access_urls(args.port)
        return 0

    if is_port_in_use(args.port):
        msg = f"Server is already running on port {args.port}."
        if args.background:
            setup_logging(background=True)
        print(msg)
        print_access_urls(args.port)
        return 0

    setup_logging(background=args.background)
    write_pid_file()
    auto_restore_if_missing(args.port)

    if not args.background:
        print_access_urls(args.port)
        print("Press Ctrl+C to stop the server.\n")

    os.chdir(CONFIG_DIR)
    if str(CONFIG_DIR) not in sys.path:
        sys.path.insert(0, str(CONFIG_DIR))
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")

    from django.core.management import execute_from_command_line

    # Ensure database schema is up to date before serving requests
    execute_from_command_line(["manage.py", "migrate", "--noinput"])
    execute_from_command_line([
        "manage.py",
        "runserver",
        f"0.0.0.0:{args.port}",
        "--noreload",
        "--insecure",
    ])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

