# ROBO DIGITAL COMPUTERS — Office Server PC Setup & Maintenance Guide

This guide explains how to set up **one Windows PC as a dedicated, unattended office server** so all other computers, laptops, and phones on your office Wi-Fi/LAN can open and use the Service Management System using a single IP address—without needing to touch the server PC after deployment.

---

## 1. How the Office Setup Works

```text
  [ Main Server PC ]  <--- Stores all data in config\db.sqlite3
  (Runs automatically       Starts automatically when Windows powers on
   in the background)       No login or open terminal window needed
          │
          ├──► Staff PC 1 (Browser: http://<SERVER-IP>:8000)
          ├──► Staff PC 2 (Browser: http://<SERVER-IP>:8000)
          └──► Mobile/Tab (Browser: http://<SERVER-IP>:8000)
```

- **Zero daily maintenance on the Server PC:** Because `ROBO_Setup.bat` registers the server as a `SYSTEM` startup task (`ROBO_Service_Management_Server`), it starts automatically whenever the server PC powers on—even before anyone logs into Windows.
- **Data never gets lost when closing browsers or restarting:** Every customer, service inward, expense, payment, and invoice is saved immediately to `config\db.sqlite3`.

---

## 2. Step-by-Step Setup on the Main Server PC

### Step 1: Check Prerequisites
1. Make sure **Python 3.11+** is installed (with **"Add Python to PATH"** checked during installation).
2. Connect the Server PC to your office router via **Ethernet cable** (recommended) or office Wi-Fi.
3. Place the project folder on a safe drive (recommended: `D:\Projects\robo service management system` so formatting `C:\` during an OS reinstall does not wipe it).

### Step 2: Run the One-Time Setup (`ROBO_Setup.bat`)
1. Open `d:\Projects\robo service management system\`.
2. Double-click **`ROBO_Setup.bat`**.
3. Follow the prompts:
   - **Server LAN IP:** Press `Enter` to accept the detected IP (e.g., `10.224.102.208` or `192.168.1.50`), or type a custom IP.
   - **Server Port:** Press `Enter` to keep `8000` (or enter another port).
   - **Secondary Backup Folder (Optional):** Enter a USB drive, external drive, `E:\ROBO_Backups`, or OneDrive/Google Drive folder path for extra OS-change protection (or press `Enter` to skip).
4. Accept the **Administrator (UAC) prompt** when asked. This automatically:
   - Opens **Windows Firewall** for your chosen port (`LocalSubnet` only, works on both Private and Public Windows network profiles).
   - Registers **`ROBO_Service_Management_Server`** (auto-starts at Windows boot).
   - Registers **`ROBO_Service_Management_DailyBackup`** (automatic backup every day at **9:00 PM**, keeping the newest 30 backups).
   - Creates a Desktop shortcut (**ROBO Service Management**) and **`Open_ROBO_Client.url`** for client PCs.
   - Opens the website in your browser automatically.

---

## 3. Essential Windows Settings for an Unattended Server PC

Because you will **not** actively use the Server PC after deployment, configure these two Windows settings so the server stays reachable 24/7:

### A. Disable Sleep / Hibernation (Important!)
If Windows goes to sleep when nobody touches the mouse/keyboard, other office PCs will lose connection until the server is woken up.
1. Open **Windows Settings → System → Power & battery** (or **Control Panel → Power Options**).
2. Under **Screen and sleep**:
   - **Put my device to sleep after (Plugged in):** Set to **Never**.
   - **Turn off my screen after:** `10 minutes` or `15 minutes` (turning off the monitor is fine—the server keeps running).

### B. Keep the Server IP Address Fixed (Static IP)
If the router restarts after a power cut, DHCP may assign a different IP to the Server PC. Choose **one** of these methods:
- **Method 1 (Easiest — Router DHCP Reservation):** Open your router admin page (`192.168.1.1` or `192.168.0.1`) → **DHCP Reservation / Address Reservation** → Bind the Server PC's MAC address to a fixed IP (e.g., `192.168.1.50`).
- **Method 2 (Windows Adapter Static IP):** Go to **Settings → Network & internet → Ethernet (or Wi-Fi) → IP assignment → Edit → Manual (IPv4)** and enter your fixed IP, Subnet prefix (`24` / `255.255.255.0`), Gateway (router IP), and DNS (`8.8.8.8`).
- **Method 3 (Hostname Fallback):** On Windows networks, other PCs can also try `http://<SERVER-PC-NAME>:8000` (for example `http://Raja:8000`).

---

## 4. Connecting Other Office Systems (Client PCs & Mobiles)

No Python or project files are needed on any other computer:
1. Copy **`Open_ROBO_Client.url`** from the Server PC's project folder onto the Desktop of every staff computer.
2. Double-click `Open_ROBO_Client.url` (or open Chrome/Edge and go to `http://<SERVER-IP>:8000`).
3. Bookmark the URL on staff browsers and mobile phones connected to the same office Wi-Fi/LAN.

---

## 5. Shop Invoice & WhatsApp Settings (`config\.env`)

Edit `config\.env` (with Notepad) if you want to customize:
- **Shop UPI / Bank Details printed on PDF Invoices:**
  ```ini
  SHOP_UPI_ID=yourshop@upi
  SHOP_UPI_PHONE=8122227042
  SHOP_BANK_NAME=Your Bank Name
  SHOP_BANK_ACCOUNT=123456789012
  SHOP_BANK_IFSC=SBIN0001234
  ```
- **WhatsApp Cloud API (optional):** Leave blank to use direct WhatsApp Web links, or fill in `WHATSAPP_ACCESS_TOKEN`, `WHATSAPP_PHONE_NUMBER_ID`, and `WHATSAPP_BUSINESS_ACCOUNT_ID`.

After editing `config\.env`, run `ROBO_Stop.bat` and then `ROBO_Start.bat` (or restart the PC) to apply changes.

---

## 6. Backups & OS Change / Reinstall Recovery

### Where All Data Is Stored
- `config\db.sqlite3` — All customers, services, expenses, payments, invoices, ledger entries, and staff accounts.
- `config\.env` — Server IP/port, secret key, UPI/bank, and WhatsApp settings.
- `config\media\` — Uploaded files (if any).

### Taking a Manual Backup Anytime
- Double-click **`backup_data.bat`**.
- It safely backs up the live database (even while staff are using the website!) into `backups\robo_backup_YYYYMMDD_HHMMSS.zip`, and copies it to `BACKUP_EXTRA_DIR` if configured.
- An automatic backup also runs daily at **9:00 PM**.

### Before Changing / Formatting Windows (OS Change)
1. Double-click **`backup_data.bat`** to capture the latest entries.
2. Copy the newest `.zip` file from `backups\` (or the entire `robo service management system` folder) to a **USB pen drive, external hard drive, or Google Drive / OneDrive**.

### Restoring After an OS Change or on a New PC
1. Install **Python 3.11+** (check **"Add Python to PATH"**).
2. Copy the `robo service management system` folder back onto the PC (make sure your `.zip` backup is inside `backups\`).
3. If `config\db.sqlite3` is missing on the new OS, double-clicking **`ROBO_Setup.bat`** will:
   - Automatically recreate `env\` and install packages.
   - **Automatically restore the latest backup `.zip` from `backups\`**.
   - Re-configure Windows Firewall, auto-start, and open the website with all your data back.
4. To manually restore a specific older backup `.zip` anytime:
   - Run **`ROBO_Stop.bat`**.
   - Run **`restore_data.bat`** and pick the backup number.
   - Run **`ROBO_Start.bat`**.

---

## 7. Quick Reference of Essential Files

| File | Purpose |
| :--- | :--- |
| `ROBO_Setup.bat` | Full one-time setup (environment, IP config, firewall, boot auto-start, browser launch) |
| `ROBO_Start.bat` | Start background server (if stopped) and open website in browser |
| `ROBO_Stop.bat` | Stop the background server cleanly |
| `Open_ROBO_Client.url` | Copy to other office PCs to open the website in 1 click |
| `backup_data.bat` | Take an immediate `.zip` backup (safe while server is running) |
| `restore_data.bat` | Restore a backup `.zip` (run `ROBO_Stop.bat` first) |
| `logs\server.log` | Server log file if you ever need to check errors |

