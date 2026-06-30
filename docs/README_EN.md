# Server Monitor Dashboard — Complete Tutorial

## Table of Contents

1. [Introduction](#introduction)
2. [Installation](#installation)
3. [Configuration](#configuration)
4. [Getting Started](#getting-started)
5. [Dashboard Tabs Explained](#dashboard-tabs-explained)
6. [Deploy as a System Service](#deploy-as-a-system-service)
7. [Helper Scripts](#helper-scripts)
8. [FAQ](#faq)
9. [Advanced Customization](#advanced-customization)

---

## Introduction

Server Monitor Dashboard is a lightweight monitoring tool for LAN Linux server clusters. It collects metrics via SSH — **no agent or daemon installation** required on target machines.

### Use Cases

- Multiple Linux workstations or servers in a lab/office
- Computational chemistry clusters running Gaussian, ORCA, and similar software
- Situations needing quick overview of cluster load and task distribution

### Architecture

```
Browser ── HTTP ── Flask (app.py) ── SSH (paramiko) ── Target Servers
                                          ├── /proc/stat, /proc/meminfo  (CPU/Memory)
                                          ├── df, lsblk                   (Disks)
                                          ├── ps                           (Processes)
                                          ├── lscpu, /proc/cpuinfo         (Hardware specs)
                                          └── date, /etc/passwd            (Clock/user sync)
```

---

## Installation

### Prerequisites

- **Control machine** (running the dashboard): Python 3.8+, network access to target SSH ports
- **Monitored servers**: Linux with SSH daemon running, password authentication enabled

### Steps

```bash
# 1. Clone the repository
git clone https://github.com/yourusername/server-monitor-dashboard.git
cd server-monitor-dashboard

# 2. (Recommended) Create a virtual environment
python3 -m venv venv
source venv/bin/activate

# 3. Install dependencies
pip install -r requirements.txt
```

Only two dependencies:
- `flask ≥ 3.0` — Web framework
- `paramiko ≥ 3.0` — SSH client library

---

## Configuration

### Create Your Config File

```bash
cp config.example.json config.json
chmod 600 config.json   # Restrict permissions to protect passwords
```

### Configuration Structure

```json
{
  "ssh": {
    "username": "your_ssh_username",
    "password": "your_ssh_password",
    "port": 22,
    "timeout": 10
  },
  "polling_interval": 10,
  "servers": [
    {"ip": "192.168.1.101", "name": "GPU-Node-1", "owner": "Alice"},
    {"ip": "192.168.1.102", "name": "GPU-Node-2", "owner": "Bob"},
    {"ip": "192.168.1.200", "name": "Switch",    "method": "ping"},
    {"ip": "192.168.1.201", "name": "NAS",       "method": "port", "port": 445}
  ]
}
```

### Global SSH Config (`ssh`)

| Field | Type | Default | Description |
|-------|------|---------|-------------|
| `username` | string | (required) | SSH login username |
| `password` | string | (required) | SSH login password |
| `port` | int | 22 | SSH port number |
| `timeout` | int | 5 | Connection timeout in seconds |

### Server Entry Fields (`servers[]`)

| Field | Type | Required | Description |
|-------|------|----------|-------------|
| `ip` | string | Yes | IP address |
| `name` | string | No | Display name (falls back to IP) |
| `owner` | string | No | Owner name for filtering and grouping |
| `username` | string | No | Override global SSH username |
| `password` | string | No | Override global SSH password |
| `port` | int | No | Override global SSH port |
| `timeout` | int | No | Override global timeout (seconds), useful for slow machines |
| `method` | string | No | Monitoring method: `ssh` (default) / `ping` / `port` |

### Three Monitoring Methods

#### 1. SSH (default, full metrics)

```
{"ip": "192.168.1.101", "name": "Workstation-1"}
```

Collects: CPU usage, CPU model/cores/temperature, memory usage, disk usage, OS version, kernel version, running Gaussian/ORCA task count.

#### 2. Ping (online check only)

```
{"ip": "192.168.1.1", "name": "Router", "method": "ping"}
```

Sends 1 ICMP ping packet to determine online status. Suitable for routers, switches, and other devices without SSH.

#### 3. Port (TCP connectivity check)

```
{"ip": "192.168.1.201", "name": "NAS", "method": "port", "port": 445}
```

Attempts a TCP connection to the specified port. Suitable for NAS devices, printers, etc.

### Example: Multi-User Cluster

```json
{
  "ssh": {
    "username": "admin",
    "password": "shared-cluster-password",
    "port": 22,
    "timeout": 10
  },
  "polling_interval": 10,
  "servers": [
    {"ip": "10.0.0.1", "name": "node01", "owner": "Alice"},
    {"ip": "10.0.0.2", "name": "node02", "owner": "Alice"},
    {"ip": "10.0.0.3", "name": "node03", "owner": "Bob"},
    {"ip": "10.0.0.4", "name": "node04", "owner": "Bob"},
    {"ip": "10.0.0.5", "name": "node05", "owner": "Charlie"},
    {"ip": "10.0.0.10", "name": "Storage", "owner": "Admin", "timeout": 60},
    {"ip": "10.0.0.254", "name": "Gateway", "method": "ping"}
  ]
}
```

---

## Getting Started

### Start the Dashboard

```bash
python app.py
```

You should see output like:

```
 * Running on http://0.0.0.0:5000
```

The dashboard listens on port 5000 on all interfaces. LAN machines can access it at `http://<control-machine-ip>:5000`.

### Open in Browser

Navigate to `http://localhost:5000` (locally) or `http://<control-machine-ip>:5000` (from other LAN machines).

On first load, the page shows "Collecting server data..." for a few seconds until all server cards appear.

### Page Layout

- **Header** — Title and last-updated timestamp
- **Tab Bar** — 7 functional tabs
- **Filter Bar** — Filter server cards by owner (servers tab only)
- **Card Grid** — One card per server
- **Log Panel** — Task completion event log (servers tab only)
- **Footer** — Auto-refresh countdown

---

## Dashboard Tabs Explained

### 1. Servers (服务器监控)

The main tab, displaying all servers as a card grid. Each card shows:

| Element | Description |
|---------|-------------|
| Status dot | 🟢 OK / 🟡 Warn (memory>80% or temp>60°C) / 🔴 Critical (CPU>90% or temp>80°C or offline) |
| IP address | Clickable — opens the server's real-time top page |
| Owner tag | Owner name |
| Task badge | Running Gaussian/ORCA count + other heavy processes |
| CPU model | With release year |
| Cores | Physical cores / logical threads |
| CPU bar | Percentage with color (>90% turns red) |
| Memory bar | Used/Total GB + percentage (>80% turns yellow) |
| Disk bar | Used/Total GB + percentage |
| CPU temp | Temperature with color (>60°C yellow, >80°C red) |

**Filtering:** If servers have different owners, the filter bar appears automatically. Click owner chips to show/hide.

**Click a card** to open the real-time `top` process view in a new window.

### 2. Tasks (任务)

All Gaussian and ORCA jobs across the cluster:

| Column | Description |
|--------|-------------|
| Server | IP + owner |
| Submitter | Auto-extracted from working directory path `/home/username/...` |
| PID | Process ID |
| Type | Gaussian (blue) / ORCA (yellow) |
| Process | Executable name (e.g., `l1.exe`) |
| Memory | Current RSS memory usage |
| CPU Time | Cumulative CPU time |
| Runtime | Elapsed time since start |
| Start Time | Process start timestamp |
| Directory | Working directory path |

**Auto-refresh:** Every 10 seconds.

**Task Completion Notifications:** When a task disappears (process exits), a toast popup appears in the top-right corner and the event is logged in the log panel.

### 3. Other (其他)

Lists non-Gaussian/ORCA high-CPU processes (>800% CPU, i.e., exceeding 8 full threads). Helps identify resource hogs.

### 4. Disks (磁盘)

Tree view of disk layout per server:

- **Disk block** — Name, model, capacity, SSD/HDD tag
- **Health status** — 🟢 Good (<80%) / 🟡 Caution (80-95%) / 🔴 Warning (>95%) / ⚫ Idle (no partitions)
- **Partition table** — Device name, filesystem, mount point, usage bar

### 5. Specs (配置)

Hardware specification detail cards:

| Field | Description |
|-------|-------------|
| CPU Model | Full model name |
| Microarchitecture | e.g., "Skylake-SP", "Zen 3 (Milan)" |
| IPC Range | Theoretical instructions per cycle per core |
| Cores | Cores per socket × sockets = total threads |
| Frequency | Max frequency |
| Cache | L3 cache size |
| Network | NIC IP address list |

### 6. Sync (同步)

Cluster consistency checks:

- **Timezone distribution** — Server count per timezone
- **Clock drift** — Deviation from median time (≤2s OK, 2-5s caution, >5s critical)
- **User/Group lists** — UID:GID comparison across servers

Click the **🔧 Fix Clock** button to generate `date -s` commands for drifted servers.

### 7. Cluster Info (集群信息)

Servers grouped by owner, showing machine count and total core count per owner.

---

## Deploy as a System Service

Use systemd for automatic startup and process supervision.

### Steps

```bash
# 1. Edit the service file with your actual paths
vim server-monitor.service

# 2. Copy to systemd directory
sudo cp server-monitor.service /etc/systemd/system/

# 3. Reload configuration
sudo systemctl daemon-reload

# 4. Start the service
sudo systemctl start server-monitor

# 5. Enable on boot
sudo systemctl enable server-monitor

# 6. Check status
sudo systemctl status server-monitor
```

### Service File Template

```ini
[Unit]
Description=Server Monitor Dashboard
After=network.target

[Service]
Type=simple
User=your_username
WorkingDirectory=/path/to/ServersManager
ExecStart=/usr/bin/python3 /path/to/ServersManager/app.py
Restart=always
RestartSec=5

[Install]
WantedBy=multi-user.target
```

---

## Helper Scripts

### scan_network.sh — Network Scanner

Ping sweep followed by SSH port detection.

```bash
# Default: scan 192.168.1.0/24
./scan_network.sh

# Custom network prefix
./scan_network.sh 10.0.0

# Custom network and SSH port
./scan_network.sh 10.0.0 2222
```

### scan_ssh.sh — Fast SSH Scanner

SSH port detection only (faster).

```bash
./scan_ssh.sh
./scan_ssh.sh 10.0.0
```

---

## FAQ

### Q: Some servers show "Offline — Connection failed"

**Possible causes:**
1. SSH service not running on target → `systemctl status sshd`
2. Firewall blocking SSH port → check iptables/firewalld
3. Incorrect IP address → verify in `config.json`
4. Wrong SSH password → test manually with `ssh user@ip`

### Q: Page stays on "Loading..." forever

1. Verify the control machine can reach all target servers
2. Check terminal for error logs
3. If you have many servers and some are timing out, increase the `timeout` value

### Q: How to use SSH key authentication instead of passwords?

Modify the `_ssh_connect` calls in `collector.py` and `app.py` to use `key_filename` instead of `password`:

```python
client.connect(
    hostname=hostname,
    port=port,
    username=username,
    key_filename="/path/to/private_key",
    timeout=timeout,
)
```

Or add a `key_filename` field to the SSH config in `config.json` and update the code to read it.

### Q: Does it support monitoring Windows servers?

No, the current version is Linux-only. Windows uses different filesystems and process models (`/proc` doesn't exist).

### Q: How many servers can it handle?

No hard limit. It depends on the control machine's network bandwidth and SSH concurrency. Tested successfully with 30-server clusters — each polling round takes ~2-5 seconds.

---

## Advanced Customization

### Change Listening Port

Edit the last line of `app.py`:

```python
app.run(host="0.0.0.0", port=8080, debug=False)  # Change to 8080
```

### Adjust Refresh Interval

Modify `polling_interval` in `config.json` (in seconds).

### Add Custom Metrics

1. Add new SSH commands in `collector.py`'s `_collect_one()` function
2. Parse the new data in `_parse_output()`
3. Add new fields to the returned dictionary
4. Render new metrics in `templates/dashboard.html`'s `buildCard()` function

### Add a New Tab

1. Create a new data collection function and API route in `app.py` (follow the `_collect_disks_all` pattern)
2. Add a new tab button and tab-content div in `templates/dashboard.html`
3. Add corresponding JS load and render functions

---

## License

MIT — see [LICENSE](../LICENSE)
