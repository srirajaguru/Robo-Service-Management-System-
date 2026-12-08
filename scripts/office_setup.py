"""
Interactive Office LAN Server configurator and client shortcut generator
for ROBO DIGITAL COMPUTERS - Service Management System.
"""

import argparse
import ipaddress
import shutil
import socket
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parent
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from backup_restore import (  # noqa: E402
    CONFIG_DIR,
    ENV_PATH,
    PROJECT_ROOT,
    get_configured_port,
    is_port_in_use,
    read_env_map,
)
from server_launcher import auto_restore_if_missing, get_lan_ips  # noqa: E402

ENV_EXAMPLE_PATH = CONFIG_DIR / ".env.example"
CLIENT_SHORTCUT_PATH = PROJECT_ROOT / "Open_ROBO_Client.url"


def ensure_env_file() -> None:
    """Create config/.env from .env.example if missing (e.g. fresh OS install)."""
    if not ENV_PATH.exists() and ENV_EXAMPLE_PATH.exists():
        shutil.copy2(ENV_EXAMPLE_PATH, ENV_PATH)


def update_env_values(updates: dict[str, str]) -> None:
    """Update or append key=value settings inside config/.env while preserving comments."""
    ensure_env_file()
    lines = ENV_PATH.read_text(encoding="utf-8").splitlines() if ENV_PATH.exists() else []
    remaining = dict(updates)
    new_lines: list[str] = []

    for line in lines:
        stripped = line.strip()
        if stripped and not stripped.startswith("#") and "=" in stripped:
            key = stripped.split("=", 1)[0].strip()
            if key in remaining:
                new_lines.append(f"{key}={remaining.pop(key)}")
                continue
        new_lines.append(line)

    for key, val in remaining.items():
        new_lines.append(f"{key}={val}")

    ENV_PATH.write_text("\n".join(new_lines) + "\n", encoding="utf-8")


def format_http_url(host: str, port: int) -> str:
    """Format an HTTP URL, omitting :80 for the default HTTP port."""
    return f"http://{host}/" if port == 80 else f"http://{host}:{port}/"


def write_client_shortcut(lan_ip: str, port: int) -> Path:
    """Create a double-clickable .url shortcut for other office LAN PCs."""
    host = lan_ip or socket.gethostname() or "127.0.0.1"
    url = format_http_url(host, port)
    CLIENT_SHORTCUT_PATH.write_text(f"[InternetShortcut]\nURL={url}\n", encoding="utf-8")
    return CLIENT_SHORTCUT_PATH


def prompt_ip(detected_ips: list[str], saved_ip: str) -> str:
    # Prefer live detected IP if saved_ip is missing or no longer present on this PC
    if saved_ip and (not detected_ips or saved_ip in detected_ips):
        default_ip = saved_ip
    else:
        default_ip = detected_ips[0] if detected_ips else ""
    print("\nDetected Office Network IPv4 address(es):")
    if detected_ips:
        for ip in detected_ips:
            print(f"  - {ip}")
    else:
        print("  - None detected automatically (make sure Wi-Fi/LAN is connected)")

    while True:
        hint = "press Enter for detected IP" if default_ip else "or press Enter for auto"
        prompt = f"Enter Server LAN IP for office PCs [{default_ip or 'auto'}] ({hint}): "
        choice = input(prompt).strip()
        if not choice:
            return default_ip
        try:
            ipaddress.ip_address(choice)
            if detected_ips and choice not in detected_ips:
                print(
                    f"  [Note] {choice} is not currently active on this PC "
                    f"(detected: {', '.join(detected_ips)})."
                )
                print(
                    f"         Client PCs can only connect on http://{choice}:<port>/ "
                    "once you assign that static IP to this PC."
                )
            return choice
        except ValueError:
            print("  Invalid IPv4 address. Example: 192.168.1.50")


def prompt_port(saved_port: int) -> int:
    while True:
        choice = input(f"Enter Server Port [{saved_port}]: ").strip()
        if not choice:
            return saved_port
        try:
            port = int(choice)
            if 1 <= port <= 65535:
                return port
        except ValueError:
            pass
        print("  Invalid port. Enter a number between 1 and 65535 (e.g. 8000).")


def prompt_extra_backup_dir(saved_dir: str) -> str:
    print("\nOptional OS-Change Safety Backup Folder (e.g., E:\\ROBO_Backups, USB drive, or OneDrive):")
    display = saved_dir if saved_dir else "None (only project backups\\ folder)"
    choice = input(f"Secondary backup folder path [{display}] (type 'clear' to disable): ").strip().strip('"')
    if not choice:
        return saved_dir
    if choice.lower() == "clear":
        return ""
    return choice


def run_interactive_setup() -> int:
    ensure_env_file()
    env_map = read_env_map()
    detected_ips = get_lan_ips()
    saved_ip = env_map.get("SERVER_LAN_IP", "").strip()
    saved_port = get_configured_port()
    saved_backup_dir = env_map.get("BACKUP_EXTRA_DIR", "").strip()

    print("=================================================================")
    print("  ROBO DIGITAL COMPUTERS - Office LAN Server Setup")
    print("=================================================================")

    lan_ip = prompt_ip(detected_ips, saved_ip)
    port = prompt_port(saved_port)
    extra_backup_dir = prompt_extra_backup_dir(saved_backup_dir)

    update_env_values({
        "ALLOWED_HOSTS": "*",
        "SERVER_LAN_IP": lan_ip,
        "SERVER_PORT": str(port),
        "BACKUP_EXTRA_DIR": extra_backup_dir,
    })

    auto_restore_if_missing(port)
    shortcut_path = write_client_shortcut(lan_ip, port)

    print("\nConfiguration saved to config\\.env:")
    print(f"  - Server LAN IP    : {lan_ip or '(auto)'}")
    print(f"  - Server Port      : {port}")
    print(f"  - Extra Backup Dir : {extra_backup_dir or 'Not set'}")
    print(f"  - Client Shortcut  : {shortcut_path}")
    print("    (Copy 'Open_ROBO_Client.url' to other office PCs' Desktops!)")
    return 0


def get_preferred_open_url() -> str:
    """Return the configured LAN IP URL if active on this PC, else active LAN IP, else 127.0.0.1."""
    port = get_configured_port()
    saved_ip = read_env_map().get("SERVER_LAN_IP", "").strip()
    detected = get_lan_ips()

    if saved_ip and saved_ip in detected:
        return format_http_url(saved_ip, port)

    if saved_ip and detected:
        print(
            f"[Warning] Configured SERVER_LAN_IP ({saved_ip}) is not active on this PC. "
            f"Using active LAN IP ({detected[0]}) instead. Re-run ROBO_Setup.bat to update Open_ROBO_Client.url.",
            file=sys.stderr,
        )
        return format_http_url(detected[0], port)

    if detected:
        return format_http_url(detected[0], port)

    return format_http_url("127.0.0.1", port)


def wait_until_ready(port: int, timeout_seconds: int = 25) -> bool:
    deadline = time.time() + timeout_seconds
    url = f"http://127.0.0.1:{port}/"
    while time.time() < deadline:
        if is_port_in_use(port):
            try:
                with urllib.request.urlopen(url, timeout=2) as resp:
                    if resp.status < 500:
                        return True
            except urllib.error.HTTPError as err:
                if err.code < 500:
                    return True
            except OSError:
                pass
        time.sleep(0.5)
    return is_port_in_use(port)


def main() -> int:
    parser = argparse.ArgumentParser(description="Configure ROBO Office LAN Server")
    parser.add_argument("--is-running", action="store_true", help="Exit 0 immediately if server port is open")
    parser.add_argument("--wait-ready", action="store_true", help="Wait for configured server port to listen")
    parser.add_argument("--print-local-url", action="store_true", help="Print preferred server URL (LAN IP if active, else 127.0.0.1) and exit")
    parser.add_argument("--non-interactive", action="store_true", help="Auto-detect IP and write defaults without prompts")
    args = parser.parse_args()

    if args.is_running:
        return 0 if is_port_in_use(get_configured_port()) else 1

    if args.print_local_url:
        print(get_preferred_open_url())
        return 0

    if args.wait_ready:
        port = get_configured_port()
        return 0 if wait_until_ready(port) else 1

    if args.non_interactive:
        ensure_env_file()
        env_map = read_env_map()
        detected = get_lan_ips()
        saved_ip = env_map.get("SERVER_LAN_IP", "").strip()
        lan_ip = saved_ip if (saved_ip and (not detected or saved_ip in detected)) else (detected[0] if detected else "")
        port = get_configured_port()
        update_env_values({
            "ALLOWED_HOSTS": "*",
            "SERVER_LAN_IP": lan_ip,
            "SERVER_PORT": str(port),
        })
        auto_restore_if_missing(port)
        write_client_shortcut(lan_ip, port)
        return 0

    return run_interactive_setup()


if __name__ == "__main__":
    raise SystemExit(main())

