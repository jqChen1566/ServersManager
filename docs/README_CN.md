# Server Monitor Dashboard — 完整教程

## 目录

1. [简介](#简介)
2. [安装](#安装)
3. [配置](#配置)
4. [启动与使用](#启动与使用)
5. [各功能标签详解](#各功能标签详解)
6. [部署为系统服务](#部署为系统服务)
7. [辅助脚本](#辅助脚本)
8. [常见问题](#常见问题)
9. [进阶定制](#进阶定制)

---

## 简介

Server Monitor Dashboard 是一款面向局域网 Linux 服务器集群的轻量级监控工具。它通过 SSH 远程采集各服务器的运行指标，不要求在被监控机器上安装任何 Agent 或守护进程。

### 适用场景

- 实验室/办公室的多台 Linux 工作站或服务器
- 运行 Gaussian、ORCA 等计算化学软件的计算集群
- 需要快速了解集群整体负载和任务分布的场景

### 架构

```
浏览器 ─── HTTP ─── Flask (app.py) ─── SSH (paramiko) ─── 目标服务器
                                              ├── /proc/stat, /proc/meminfo  (CPU/内存)
                                              ├── df, lsblk                   (磁盘)
                                              ├── ps                           (进程/任务)
                                              ├── lscpu, /proc/cpuinfo         (硬件规格)
                                              └── date, /etc/passwd            (时钟/用户同步)
```

---

## 安装

### 前提条件

- **主控机**（运行仪表盘的机器）：Python 3.8+，可访问目标服务器的 SSH 端口
- **被监控服务器**：Linux 系统，运行 SSH 服务 (sshd)，且主控机能用密码登录

### 步骤

```bash
# 1. 克隆仓库
git clone https://github.com/yourusername/server-monitor-dashboard.git
cd server-monitor-dashboard

# 2. (推荐) 创建虚拟环境
python3 -m venv venv
source venv/bin/activate

# 3. 安装依赖
pip install -r requirements.txt
```

依赖非常简单，只有两个包：
- `flask ≥ 3.0` — Web 框架
- `paramiko ≥ 3.0` — SSH 客户端库

---

## 配置

### 创建配置文件

```bash
cp config.example.json config.json
chmod 600 config.json   # 限制权限，保护密码
```

### 配置文件结构

```json
{
  "ssh": {
    "username": "你的SSH用户名",
    "password": "你的SSH密码",
    "port": 22,
    "timeout": 10
  },
  "polling_interval": 10,
  "servers": [
    {"ip": "192.168.1.101", "name": "GPU节点1", "owner": "张三"},
    {"ip": "192.168.1.102", "name": "GPU节点2", "owner": "李四"},
    {"ip": "192.168.1.200", "name": "交换机", "method": "ping"},
    {"ip": "192.168.1.201", "name": "NAS存储", "method": "port", "port": 445}
  ]
}
```

### 全局 SSH 配置 (`ssh`)

| 字段 | 类型 | 默认值 | 说明 |
|------|------|--------|------|
| `username` | string | (必填) | SSH 登录用户名 |
| `password` | string | (必填) | SSH 登录密码 |
| `port` | int | 22 | SSH 端口 |
| `timeout` | int | 5 | 连接超时（秒） |

### 服务器条目 (`servers[]`)

| 字段 | 类型 | 必填 | 说明 |
|------|------|------|------|
| `ip` | string | 是 | IP 地址 |
| `name` | string | 否 | 显示名称，不填则显示 IP |
| `owner` | string | 否 | 归属人，用于仪表盘筛选和分组显示 |
| `username` | string | 否 | 覆盖全局 SSH 用户名 |
| `password` | string | 否 | 覆盖全局 SSH 密码 |
| `port` | int | 否 | 覆盖全局 SSH 端口 |
| `timeout` | int | 否 | 覆盖全局超时（秒），适合响应慢的机器 |
| `method` | string | 否 | 监测方式：`ssh`(默认) / `ping` / `port` |

### 三种监测方式详解

#### 1. SSH（默认，完整监控）

```
{"ip": "192.168.1.101", "name": "工作站1"}
```

采集内容：CPU 使用率、CPU 型号/核心数/温度、内存使用、磁盘使用、操作系统版本、内核版本、运行中的 Gaussian/ORCA 任务数。

#### 2. Ping（仅在线检测）

```
{"ip": "192.168.1.1", "name": "路由器", "method": "ping"}
```

仅发送 1 个 ICMP ping 包判断是否在线。适合路由器、交换机等不支持 SSH 的设备。

#### 3. Port（端口检测）

```
{"ip": "192.168.1.201", "name": "NAS", "method": "port", "port": 445}
```

尝试 TCP 连接指定端口，判断服务是否可达。适合 NAS、打印机等设备。

### 配置示例：多用户集群

```json
{
  "ssh": {
    "username": "admin",
    "password": "集群统一密码",
    "port": 22,
    "timeout": 10
  },
  "polling_interval": 10,
  "servers": [
    {"ip": "10.0.0.1", "name": "node01", "owner": "张三"},
    {"ip": "10.0.0.2", "name": "node02", "owner": "张三"},
    {"ip": "10.0.0.3", "name": "node03", "owner": "李四"},
    {"ip": "10.0.0.4", "name": "node04", "owner": "李四"},
    {"ip": "10.0.0.5", "name": "node05", "owner": "王五"},
    {"ip": "10.0.0.10", "name": "存储服务器", "owner": "管理员", "timeout": 60},
    {"ip": "10.0.0.254", "name": "网关", "method": "ping"}
  ]
}
```

---

## 启动与使用

### 启动

```bash
python app.py
```

启动后终端输出类似：

```
 * Running on http://0.0.0.0:5000
```

表示仪表盘已在 5000 端口监听，局域网内其他机器也可以通过 `http://<主控机IP>:5000` 访问。

### 浏览器访问

打开浏览器，访问 `http://localhost:5000`（本机）或 `http://<主控机IP>:5000`（局域网其他机器）。

首次加载时页面会显示"正在采集服务器数据"，几秒后所有服务器卡片出现。

### 页面布局

- **顶部栏** — 标题和最后更新时间
- **标签栏** — 7 个功能标签页
- **筛选栏** — 按 owner 筛选服务器卡片（仅服务器标签页）
- **卡片网格** — 每台服务器一张卡片
- **日志面板** — 任务完成事件日志（仅服务器标签页）
- **底部栏** — 自动刷新倒计时

---

## 各功能标签详解

### 1. 服务器监控 (Servers)

主标签页，以卡片网格展示所有服务器。每张卡片包含：

| 元素 | 说明 |
|------|------|
| 状态圆点 | 🟢 正常 / 🟡 警告(内存>80%或温度>60°C) / 🔴 严重(CPU>90%或温度>80°C或离线) |
| IP 地址 | 服务器 IP，可点击进入 top 详情页 |
| Owner 标签 | 归属人名称 |
| 任务徽章 | 当前运行的 Gaussian/ORCA 任务数 + 其他重进程数 |
| CPU 型号 | 含上市年份 |
| 核心数 | 物理核心/逻辑线程 |
| CPU 进度条 | 百分比 + 颜色（>90% 变红） |
| 内存进度条 | 已用/总量 GB + 百分比（>80% 变黄） |
| 磁盘进度条 | 已用/总量 GB + 百分比 |
| CPU 温度 | 温度值 + 颜色（>60°C 黄，>80°C 红） |

**筛选功能：** 如果多台服务器有不同的 owner，筛选栏自动出现，可点击 owner 标签切换显示。

**点击卡片**会新窗口打开该服务器的 top 实时进程页面。

### 2. 任务 (Tasks)

展示所有服务器上运行的 Gaussian 和 ORCA 计算任务：

| 列 | 说明 |
|----|------|
| 服务器 | IP + owner |
| 提交人 | 从工作目录路径 `/home/用户名/...` 自动提取 |
| PID | 进程 ID |
| 类型 | Gaussian(蓝色) / ORCA(黄色) |
| 进程 | 可执行文件名（如 `l1.exe`） |
| 内存 | 当前 RSS 内存占用 |
| CPU时间 | 累计 CPU 时间 |
| 运行时长 | 已运行时间 |
| 提交时间 | 进程启动时间 |
| 目录 | 工作目录路径 |

**自动刷新**：每 10 秒更新。

**任务完成通知**：当检测到任务消失（进程退出），会在页面右上角弹窗提示，并记录在日志面板中。

### 3. 其他 (Other)

列出非 Gaussian/ORCA 的高 CPU 使用进程（>800% CPU，即超过 8 个线程满载），帮助发现 "资源黑洞"。

### 4. 磁盘 (Disks)

每台服务器的磁盘布局树状展示：

- **磁盘块** — 显示名称、型号、容量、SSD/HDD 标签
- **健康度** — 🟢健康(<80%) / 🟡注意(80-95%) / 🔴警告(>95%) / ⚫空闲(无分区)
- **分区表** — 每个分区的设备名、文件系统、挂载点、用量进度条

### 5. 配置 (Specs)

硬件规格详情卡片：

| 字段 | 说明 |
|------|------|
| CPU 型号 | 完整型号名 |
| 微架构标签 | 如 "Skylake-SP"、"Zen 3 (Milan)" |
| IPC 范围 | 理论单核每周期指令数 |
| 核心 | 每路核心数 × 路数 = 总线程数 |
| 频率 | 最大频率 |
| 缓存 | L3 缓存大小 |
| 网络 | 网卡 IP 地址列表 |

### 6. 同步 (Sync)

集群一致性检查：

- **时区分布** — 统计各时区服务器数量
- **时钟偏差** — 与中位时间的偏差（≤2s 正常，2-5s 注意，>5s 异常）
- **用户/组列表** — 每台服务器的普通用户 UID:GID 对比

点击 **🔧 校正时钟** 按钮可生成各偏差服务器的 `date -s` 命令。

### 7. 集群信息 (Cluster)

按 owner 分组展示服务器清单，显示每人名下的服务器数量和总核心数。

---

## 部署为系统服务

使用 systemd 实现开机自启和进程守护。

### 步骤

```bash
# 1. 编辑服务文件，修改 User、WorkingDirectory、ExecStart 为你的实际值
vim server-monitor.service

# 2. 复制到 systemd 目录
sudo cp server-monitor.service /etc/systemd/system/

# 3. 重新加载配置
sudo systemctl daemon-reload

# 4. 启动服务
sudo systemctl start server-monitor

# 5. 设置开机自启
sudo systemctl enable server-monitor

# 6. 查看状态
sudo systemctl status server-monitor
```

### 服务文件模板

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

## 辅助脚本

### scan_network.sh — 网络扫描

先 ping 扫描存活主机，再检测 SSH 端口。

```bash
# 默认扫描 192.168.1.0/24
./scan_network.sh

# 指定网段
./scan_network.sh 10.0.0

# 指定网段和端口
./scan_network.sh 10.0.0 2222
```

### scan_ssh.sh — 快速 SSH 扫描

仅检测 SSH 端口，速度更快。

```bash
./scan_ssh.sh
./scan_ssh.sh 10.0.0
```

---

## 常见问题

### Q: 某些服务器显示"离线 — Connection failed"

**可能原因：**
1. 目标服务器 SSH 服务未运行 → `systemctl status sshd`
2. 防火墙阻止了 SSH 端口 → 检查 iptables/firewalld
3. IP 地址拼写错误 → 核对 `config.json`
4. SSH 密码错误 → 手动 `ssh user@ip` 验证

### Q: 页面一直显示"加载中"

1. 检查主控机能否访问所有目标服务器
2. 查看终端是否有错误日志
3. 如果服务器数量多且部分超时，考虑增大 `timeout` 值

### Q: 如何改用 SSH 密钥认证？

修改 `collector.py` 和 `app.py` 中的 `_ssh_connect` 调用，将 `password` 参数替换为 `key_filename`：

```python
client.connect(
    hostname=hostname,
    port=port,
    username=username,
    key_filename="/path/to/private_key",
    timeout=timeout,
)
```

或者直接修改 `config.json`，在 ssh 配置中添加 `key_filename` 字段，然后修改代码读取该字段。

### Q: 支持监控 Windows 服务器吗？

当前版本仅支持 Linux。Windows 的 `/proc` 文件系统和进程模型不同，无法直接兼容。

### Q: 最多支持多少台服务器？

理论上没有硬性限制。实际取决于主控机的网络带宽和 SSH 并发连接数。在 30 台服务器的集群中运行良好，每轮采集耗时约 2-5 秒。

---

## 进阶定制

### 修改监听端口

编辑 `app.py` 最后一行：

```python
app.run(host="0.0.0.0", port=8080, debug=False)  # 改为 8080
```

### 调整刷新间隔

修改 `config.json` 中的 `polling_interval`（秒），或在环境变量中覆盖。

### 添加自定义监控指标

1. 在 `collector.py` 的 `_collect_one()` 函数中添加新的 SSH 命令
2. 在 `_parse_output()` 中解析新数据
3. 在返回的字典中添加新字段
4. 在 `templates/dashboard.html` 的 `buildCard()` 中渲染新指标

### 添加新标签页

1. 在 `app.py` 中创建新的数据采集函数和 API 路由（参考 `_collect_disks_all` 模式）
2. 在 `templates/dashboard.html` 中添加新的 tab 按钮和 tab-content 区域
3. 添加对应的 JS 加载和渲染函数

---

## License

MIT — 详见 [LICENSE](../LICENSE)
