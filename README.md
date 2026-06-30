# Server Monitor Dashboard

[English](#english) | [中文](#chinese)

---

<a name="english"></a>
## English

A lightweight, agentless LAN server monitoring dashboard. Collects CPU usage, memory, disk, temperature, and running tasks from Linux servers **via SSH** — no agent installation required on target machines.

### Features

- **Agentless** — only needs SSH access; no software to install on monitored servers
- **Real-time Monitoring** — CPU, memory, disk usage, CPU temperature, and hardware specs
- **Task Tracking** — automatically discovers Gaussian/ORCA computational chemistry jobs and other heavy processes
- **Multi-tab Dashboard** — Servers / Tasks / Disks / Specs / Sync / Cluster overview
- **Owner-based Filtering** — filter server cards by owner for large clusters
- **Task Completion Notifications** — toast popups and logs when Gaussian/ORCA jobs finish
- **Flexible Monitoring Methods** — SSH (full metrics), ping (online only), TCP port (online only)
- **Service Deployment** — systemd unit file included for production use

### Quick Start

```bash
# 1. Clone the repository
git clone https://github.com/yourusername/server-monitor-dashboard.git
cd server-monitor-dashboard

# 2. Install dependencies
pip install -r requirements.txt

# 3. Create your config file
cp config.example.json config.json
# Edit config.json with your server list and SSH credentials
vim config.json

# 4. Start the dashboard
python app.py

# 5. Open your browser
# http://<this-machine-ip>:5000
```

### Configuration

See [`config.example.json`](config.example.json) for a complete example.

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
    {"ip": "192.168.1.101", "name": "Server-1"},
    {"ip": "192.168.1.102", "name": "Server-2", "username": "other_user"},
    {"ip": "192.168.1.200", "name": "Router",  "method": "ping"},
    {"ip": "192.168.1.201", "name": "NAS",     "method": "port", "port": 445}
  ]
}
```

**Server entry fields:**

| Field | Required | Description |
|-------|----------|-------------|
| `ip` | Yes | Server IP address |
| `name` | No | Display name (falls back to IP) |
| `username` | No | Per-server SSH username (overrides global) |
| `password` | No | Per-server SSH password (overrides global) |
| `port` | No | Per-server SSH port (overrides global) |
| `timeout` | No | Per-server SSH timeout in seconds |
| `method` | No | Monitoring method: `ssh` (default), `ping`, or `port` |

**Monitoring methods:**
- **ssh** — full metrics via SSH (CPU, memory, disk, temp, tasks)
- **ping** — online/offline status only (no SSH required)
- **port** — TCP port connectivity check (e.g., port 445 for SMB)

### Requirements

- Python 3.8+
- Flask ≥ 3.0
- Paramiko ≥ 3.0
- Target servers need SSH service (port 22 by default)

### Dashboard Tabs

| Tab | Description |
|-----|-------------|
| **服务器监控 (Servers)** | CPU/memory/disk bars, temperature, online status for all servers |
| **任务 (Tasks)** | Gaussian and ORCA jobs with PID, memory, runtime, submitter |
| **其他 (Other)** | Heavy non-Gaussian/ORCA processes (>800% CPU) |
| **磁盘 (Disks)** | Disk/partition layout, SSD/HDD detection, usage health |
| **配置 (Specs)** | CPU model, microarchitecture, IPC range, cores, cache, network |
| **同步 (Sync)** | Clock drift detection, timezone distribution, user/group sync |
| **集群信息 (Cluster)** | Server grouping by owner with core counts |

### Deploy as a Service

```bash
# Copy and edit the service file
sudo cp server-monitor.service /etc/systemd/system/
sudo vim /etc/systemd/system/server-monitor.service

# Enable and start
sudo systemctl daemon-reload
sudo systemctl enable --now server-monitor
```

### Helper Scripts

- `scan_network.sh [network_prefix] [ssh_port]` — Ping sweep then SSH port check
- `scan_ssh.sh [network_prefix]` — Fast SSH port scan

### Security Notes

- This tool uses **password-based SSH**. Consider using SSH keys for production.
- The `config.json` file contains plaintext credentials — restrict file permissions (`chmod 600`).
- `config.json` is in `.gitignore` and should **never** be committed.

---

<a name="chinese"></a>
## 中文

一款轻量级、免安装的局域网服务器监控仪表盘。通过 SSH 采集 Linux 服务器的 CPU 占用率、内存用量、磁盘使用、温度以及运行中的计算任务——**无需在目标服务器上安装任何软件**。

### 功能特点

- **免 Agent** — 仅需 SSH 访问权限，被监控服务器无需安装任何软件
- **实时监控** — CPU、内存、磁盘使用率、CPU 温度、硬件规格
- **任务追踪** — 自动发现 Gaussian/ORCA 计算化学任务及其他高负载进程
- **多标签仪表盘** — 服务器监控 / 任务列表 / 磁盘信息 / 硬件配置 / 同步检查 / 集群概览
- **按归属筛选** — 可按服务器 owner 筛选卡片，适合多用户集群
- **任务完成通知** — Gaussian/ORCA 任务完成时弹窗提示并记录日志
- **灵活的监测方式** — SSH（完整指标）、ping（仅在线状态）、TCP 端口（仅连通性）
- **生产级部署** — 附带 systemd 服务文件

### 快速开始

```bash
# 1. 克隆仓库
git clone https://github.com/yourusername/server-monitor-dashboard.git
cd server-monitor-dashboard

# 2. 安装依赖
pip install -r requirements.txt

# 3. 创建配置文件
cp config.example.json config.json
# 编辑 config.json，填入服务器列表和 SSH 凭据
vim config.json

# 4. 启动仪表盘
python app.py

# 5. 浏览器打开
# http://<本机IP>:5000
```

### 配置文件说明

参见 [`config.example.json`](config.example.json) 完整示例。

```json
{
  "ssh": {
    "username": "SSH用户名",
    "password": "SSH密码",
    "port": 22,
    "timeout": 10
  },
  "polling_interval": 10,
  "servers": [
    {"ip": "192.168.1.101", "name": "服务器1"},
    {"ip": "192.168.1.102", "name": "服务器2", "username": "其他用户"},
    {"ip": "192.168.1.200", "name": "路由器", "method": "ping"},
    {"ip": "192.168.1.201", "name": "NAS",    "method": "port", "port": 445}
  ]
}
```

**服务器条目字段：**

| 字段 | 必填 | 说明 |
|------|------|------|
| `ip` | 是 | 服务器 IP 地址 |
| `name` | 否 | 显示名称（不填则显示 IP） |
| `username` | 否 | 该服务器的 SSH 用户名（覆盖全局设置） |
| `password` | 否 | 该服务器的 SSH 密码（覆盖全局设置） |
| `port` | 否 | 该服务器的 SSH 端口（覆盖全局设置） |
| `timeout` | 否 | 该服务器的 SSH 超时时间（秒） |
| `method` | 否 | 监测方式：`ssh`（默认）、`ping`、`port` |

**监测方式说明：**
- **ssh** — 通过 SSH 采集完整指标（CPU、内存、磁盘、温度、任务）
- **ping** — 仅检测在线状态（无需 SSH）
- **port** — TCP 端口连通性检测（如 445 端口检测 SMB 服务）

### 环境要求

- Python 3.8+
- Flask ≥ 3.0
- Paramiko ≥ 3.0
- 被监控服务器需开启 SSH 服务（默认 22 端口）

### 仪表盘标签页

| 标签页 | 说明 |
|--------|------|
| **服务器监控** | CPU/内存/磁盘进度条、温度、在线状态总览 |
| **任务** | Gaussian 和 ORCA 作业列表，含 PID、内存、运行时长、提交人 |
| **其他** | 非 Gaussian/ORCA 的高 CPU 进程（>800% CPU） |
| **磁盘** | 磁盘分区布局、SSD/HDD 识别、使用率健康度 |
| **配置** | CPU 型号、微架构、IPC 理论值、核心数、缓存、网络接口 |
| **同步** | 时钟偏差检测、时区分布、用户/组同步 |
| **集群信息** | 按归属人分组的服务器清单及核心数统计 |

### 部署为系统服务

```bash
# 复制并编辑服务文件
sudo cp server-monitor.service /etc/systemd/system/
sudo vim /etc/systemd/system/server-monitor.service

# 启用并启动
sudo systemctl daemon-reload
sudo systemctl enable --now server-monitor
```

### 辅助脚本

- `scan_network.sh [网段前缀] [SSH端口]` — 先 ping 扫描再检测 SSH 端口
- `scan_ssh.sh [网段前缀]` — 快速 SSH 端口扫描

### 安全提醒

- 本工具使用**密码认证** SSH。生产环境建议改用 SSH 密钥认证。
- `config.json` 包含明文密码，请设置文件权限 (`chmod 600`)。
- `config.json` 已加入 `.gitignore`，**切勿**提交到版本库。

---

## License

[MIT](LICENSE)
