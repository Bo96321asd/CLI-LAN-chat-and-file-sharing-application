# Socket Programming: CLI LAN chat and file sharing application (boosted by AI)

![Protocol](https://img.shields.io/badge/Protocol-TCP%2FUDP-green?style=flat-square)
![Architecture](https://img.shields.io/badge/Architecture-P2P%2FMulti--threaded-orange?style=flat-square)
![Language](https://img.shields.io/badge/Python-3.8+-blue?style=flat-square&logo=python&logoColor=white)
![Interface](https://img.shields.io/badge/Interface-CLI-lightgrey?style=flat-square)

## Table of contents

+ [General](#general)
+ [Instruction](#instruction)
  + [1. Installation](#1-installation)
  + [2. How to Run](#2-how-to-run)
  + [3. Commands](#3-commands)
  + [4. How to Test](#4-how-to-test)

## General

**Author:** Vo Hoang Anh Tuan

## Instruction

### 1. Installation

`Python 3.8+` (socket and threading standard libraries).

Install `prompt_toolkit` (optional) (recommended for better console UI):

```bash
pip install prompt_toolkit
```

Allow `inbound TCP and UDP` (Run as Administrator):

```powershell
New-NetFirewallRule -DisplayName "LANChat TCP 5000" -Direction Inbound -Protocol TCP -LocalPort 5000 -Profile Any -Action Allow
New-NetFirewallRule -DisplayName "LANChat UDP 9999" -Direction Inbound -Protocol UDP -LocalPort 9999 -Profile Any -Action Allow
```

If you previously dismissed a Windows Firewall prompt for Python, check for `hidden Block rules on python.exe`:
```powershell
Get-NetFirewallApplicationFilter | Where-Object { $_.Program -like "*python*" } | Get-NetFirewallRule | Select-Object DisplayName, Action, Profile, Enabled
```

---

### 2. How to Run

| Argument | Default | Description |
| :--- | :--- | :--- |
| `--name <name>` | Input | Your display name on the LAN |
| `--port <int>` | 5000 | TCP port for incoming chat and file connections |
| `--udp-port <int>` | 9999 | Shared UDP port for peer discovery broadcast |
| `--bcast <address>` | 255.255.255.255 | UDP broadcast/target address (can be repeated multiple times) |
| `--downloads <directory>` | Downloads | Folder where received files are saved |
| `--ui <mode>` | auto | Console UI backend: auto, prompt_toolkit, or manual |

Run on `different computers` on the same LAN/hotspot

```bash
# Computer 1
python src/main.py --name <name1>

# Computer 2
python src/main.py --name <name2>
```

If your campus/public Wi-Fi blocks UDP broadcast packets (255.255.255.255), either connect all machines to a phone/mobile hotspot, or pass peer IPs explicitly using repeated `--bcast flags` (can use repeated --bcast):

```bash
python src/main.py --name <name> --port 5000 --bcast <IP1> --bcast <IP2>
```

Run `on one Machine` (use a different --port for each terminal):

```bash
# Terminal 1
python src/main.py --name <name1> --port 5000

# Terminal 2
python src/main.py --name <name2> --port 5001
```

---

### 3. Commands

| Command | Description |
| :--- | :--- |
| `/list` | Show online users with number, name, IP:port, status, and unread counter |
| `/chat <name\|number>` | Open or switch to a chat with the selected user |
| `<any text>` | Send a chat message to the current partner |
| `/send <file>` | Send a file to the current partner in a background thread |
| `/leave` | Close the current chat connection |
| `/status <online\|away>` | Change your online status |
| `/help` | Show all available commands |
| `/quit` | Gracefully close all chats, notify peers, and exit |

---
