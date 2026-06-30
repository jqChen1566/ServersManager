import time
from concurrent.futures import ThreadPoolExecutor, as_completed

import paramiko


def _ssh_connect(client, hostname, port, username, password, timeout):
    """带统一超时的 SSH 连接，避免认证慢的服务器误报。"""
    client.connect(
        hostname=hostname,
        port=port,
        username=username,
        password=password,
        timeout=timeout,
        banner_timeout=timeout,
        auth_timeout=timeout,
    )


def collect_all(config):
    """并行采集所有服务器的指标。返回 {ip: server_data, ...}。"""
    servers = config["servers"]
    ssh_conf = config["ssh"]
    results = {}
    max_workers = len(servers)

    with ThreadPoolExecutor(max_workers=max_workers) as executor:
        futures = {}
        for s in servers:
            method = s.get("method", "ssh")
            if method == "ping":
                fut = executor.submit(_check_ping, s)
            elif method == "port":
                fut = executor.submit(_check_port, s)
            else:
                fut = executor.submit(_collect_one, s, ssh_conf)
            futures[fut] = s

        for future in as_completed(futures):
            server = futures[future]
            try:
                results[server["ip"]] = future.result(timeout=90)
            except Exception as e:
                results[server["ip"]] = {
                    "name": server.get("name") or server["ip"],
                    "ip": server["ip"],
                    "owner": server.get("owner", ""),
                    "method": server.get("method", "ssh"),
                    "online": False,
                    "error": _classify_error(e),
                }

    # 保持 servers 配置的顺序
    ordered = {}
    for s in servers:
        ip = s["ip"]
        if ip in results:
            ordered[ip] = results[ip]
    return ordered


def _check_ping(server):
    """ping 检测，仅返回在线状态。"""
    import subprocess
    ip = server["ip"]
    name = server.get("name") or ip
    owner = server.get("owner", "")
    ret = subprocess.run(
        ["ping", "-c", "1", "-W", "2", ip],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
    )
    online = ret.returncode == 0
    return {
        "name": name, "ip": ip, "owner": owner,
        "method": "ping", "online": online, "tasks_count": 0,
        "error": "" if online else "Ping 无响应",
    }


def _check_port(server):
    """TCP 端口检测，仅返回在线状态。"""
    import socket
    ip = server["ip"]
    name = server.get("name") or ip
    owner = server.get("owner", "")
    port = server.get("port", 445)
    try:
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.settimeout(3)
        result = sock.connect_ex((ip, port))
        sock.close()
        online = result == 0
        return {
            "name": name, "ip": ip, "owner": owner,
            "method": "port", "online": online, "tasks_count": 0,
            "error": "" if online else f"端口 {port} 无响应",
        }
    except Exception as e:
        return {
            "name": name, "ip": ip, "owner": owner,
            "method": "port", "online": False, "tasks_count": 0,
            "error": f"端口检测失败: {e}",
        }


def find_server(config, ip):
    """根据 IP 查找服务器配置条目。"""
    for s in config.get("servers", []):
        if s["ip"] == ip:
            return s
    return None


def list_tasks(server_entry, ssh_conf):
    """SSH 到指定服务器，列出所有 Gaussian/ORCA 任务及详细信息。"""
    ip = server_entry["ip"]
    client = paramiko.SSHClient()
    client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    try:
        _ssh_connect(client, ip,
            server_entry.get("port", ssh_conf.get("port", 22)),
            server_entry.get("username", ssh_conf["username"]),
            server_entry.get("password", ssh_conf["password"]),
            server_entry.get("timeout", ssh_conf.get("timeout", 5)))
        # 找到所有 Gaussian/ORCA 进程，获取 PID, RSS(内存kB), TIME(CPU时间), etime(已运行时长), lstart(提交时间), cwd(工作目录), inp文件
        cmd = (
            "ps -eo pid,comm --no-headers 2>/dev/null | "
            "grep -iE 'l[0-9]+\\.exe$|\\borca\\b' | "
            "awk '{print $1}' | "
            "while read pid; do "
            "  info=$(ps -o rss= -o time= -o etime= --no-headers -p $pid 2>/dev/null | awk '{print $1\",\"$2\",\"$3}'); "
            "  lstart=$(ps -o lstart= --no-headers -p $pid 2>/dev/null | sed 's/^[[:space:]]*//;s/[[:space:]]*$//'); "
            "  cwd=$(readlink -f /proc/$pid/cwd 2>/dev/null); "
            "  comm=$(cat /proc/$pid/comm 2>/dev/null); "
            "  inp=$(tr '\\0' '\\n' < /proc/$pid/cmdline 2>/dev/null | grep -iE '\\.(inp|gjf|com)$' | head -1 | xargs basename 2>/dev/null); "
            "  echo \"$pid|$comm|${info}|${lstart:-?}|${cwd:-?}|${inp:-?}\"; "
            "done"
        )
        stdin, stdout, stderr = client.exec_command(cmd)
        output = stdout.read().decode("utf-8", errors="replace").strip()
        tasks = []
        if output:
            for line in output.split("\n"):
                parts = line.split("|")
                if len(parts) >= 5:
                    pid = parts[0]
                    name = parts[1]
                    # info 格式: "RSS,CPU_TIME,ELAPSED" (由 awk 以 , 分隔，避免与外部 | 冲突)
                    info = parts[2].strip().split(",")
                    mem_kb = info[0].strip() if len(info) > 0 else "0"
                    cpu_time = info[1].strip() if len(info) > 1 else ""
                    elapsed = info[2].strip() if len(info) > 2 else ""
                    lstart = parts[3] if parts[3] != "?" else ""
                    cwd = parts[4]
                    inp_file = parts[5] if len(parts) > 5 else ""

                    # 解析内存 (kB -> GB)
                    try:
                        mem_gb = int(mem_kb) / (1024 * 1024)
                    except ValueError:
                        mem_gb = 0.0

                    # 提取提交人：Gaussian 从 cwd 路径中取 /home/用户名/ 后的第一级目录
                    submitter = ""
                    cwd_parts = cwd.split("/")
                    if "home" in cwd_parts:
                        idx = cwd_parts.index("home")
                        if len(cwd_parts) > idx + 2:
                            submitter = cwd_parts[idx + 2]

                    tasks.append({
                        "pid": pid,
                        "name": name,
                        "cwd": cwd,
                        "inp_file": inp_file,
                        "submitter": submitter,
                        "mem_gb": round(mem_gb, 2),
                        "cpu_time": cpu_time,
                        "elapsed": elapsed,
                        "lstart": lstart,
                    })
        return tasks
    except Exception as e:
        return [{"pid": "?", "name": "ERROR", "cwd": str(e),
                 "submitter": "", "mem_gb": 0, "cpu_time": ""}]
    finally:
        client.close()


def run_top(server_entry, ssh_conf):
    """SSH 到指定服务器运行 top -bn1，返回纯文本。"""
    ip = server_entry["ip"]
    client = paramiko.SSHClient()
    client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    try:
        _ssh_connect(client, ip,
            server_entry.get("port", ssh_conf.get("port", 22)),
            server_entry.get("username", ssh_conf["username"]),
            server_entry.get("password", ssh_conf["password"]),
            server_entry.get("timeout", ssh_conf.get("timeout", 5)))
        stdin, stdout, stderr = client.exec_command("top -bn1 2>/dev/null | head -30")
        return stdout.read().decode("utf-8", errors="replace")
    except Exception as e:
        return f"[ERROR] {_classify_error(e)}"
    finally:
        client.close()


def _classify_error(e):
    msg = str(e)
    if isinstance(e, paramiko.AuthenticationException):
        return "Authentication failed"
    if isinstance(e, paramiko.BadHostKeyException):
        return "Host key mismatch"
    if isinstance(e, (OSError, paramiko.SSHException)):
        lower = msg.lower()
        if "timed out" in lower or "timeout" in lower or "refused" in lower or "unreachable" in lower or "no route" in lower:
            return "Connection failed"
        return f"SSH error: {msg}"
    import socket
    if isinstance(e, socket.timeout):
        return "Connection timeout"
    if isinstance(e, EOFError):
        return "SSH session dropped"
    return f"Error: {msg}"


def _collect_one(server_entry, ssh_conf):
    """采集单台服务器的指标。成功返回 dict，失败 raise 异常。"""
    ip = server_entry["ip"]
    name = server_entry.get("name") or ip
    owner = server_entry.get("owner", "")

    client = paramiko.SSHClient()
    client.set_missing_host_key_policy(paramiko.AutoAddPolicy())

    try:
        _ssh_connect(client, ip,
            server_entry.get("port", ssh_conf.get("port", 22)),
            server_entry.get("username", ssh_conf["username"]),
            server_entry.get("password", ssh_conf["password"]),
            server_entry.get("timeout", ssh_conf.get("timeout", 5)))

        # 一次性执行所有命令，减少 SSH 往返
        cmd = (
            "head -1 /proc/stat; "
            "sleep 0.5; "
            "head -1 /proc/stat; "
            "echo '---CPUINFO---'; "
            "cat /proc/cpuinfo 2>/dev/null | grep 'model name' | head -1; "
            "echo '---CORES---'; "
            "grep 'cpu cores' /proc/cpuinfo 2>/dev/null | uniq; "
            "echo '---SOCKETS---'; "
            "grep 'physical id' /proc/cpuinfo 2>/dev/null | sort -u | wc -l; "
            "echo '---NPROC---'; "
            "nproc; "
            "echo '---MEM---'; "
            "grep -E '^(MemTotal|MemAvailable|MemFree|Buffers|Cached):' /proc/meminfo; "
            "echo '---DISK---'; "
            "df -B1 -x tmpfs -x devtmpfs -x squashfs -x overlay --total 2>/dev/null | tail -1; "
            "echo '---OS---'; "
            "cat /etc/os-release 2>/dev/null | grep '^PRETTY_NAME=' | cut -d= -f2 | tr -d '\"'; "
            "echo '---KERNEL---'; "
            "uname -r; "
            "echo '---TASKS---'; "
            "ps -eo comm 2>/dev/null | grep -ciE '^l[0-9]+\\.exe$|^orca$'; "
            "echo '---TEMP---'; "
            "for h in /sys/class/hwmon/hwmon*; do "
            "  if [ -r \"$h/name\" ]; then "
            "    n=$(cat \"$h/name\" 2>/dev/null); "
            "    for t in \"$h\"/temp*_input; do "
            "      if [ -r \"$t\" ]; then "
            "        base=${t%_input}; "
            "        label=$(cat \"${base}_label\" 2>/dev/null); "
            "        val=$(cat \"$t\" 2>/dev/null); "
            "        echo \"hwmon_${n}_${label:-temp}:${val}\"; "
            "      fi; "
            "    done; "
            "  fi; "
            "done; "
            "for z in /sys/class/thermal/thermal_zone*/temp; do "
            "  if [ -r \"$z\" ]; then "
            "    t=$(cat \"$z\" 2>/dev/null); "
            "    type=$(cat \"${z%temp}type\" 2>/dev/null); "
            "    echo \"thermal_${type}:${t}\"; "
            "  fi; "
            "done; "
            "echo '---TASKS_OTHER---'; "
            "ps -eo comm,pcpu,user --no-headers 2>/dev/null | "
            "grep -viE '^l[0-9]+\\.exe|\\borca\\b' | "
            "awk -v u=\"$(whoami)\" '$3==u && $2>800{sum+=int(($2+799)/800)}END{print sum+0}'"
        )
        stdin, stdout, stderr = client.exec_command(cmd)
        output = stdout.read().decode("utf-8", errors="replace")

        return _parse_output(output, name, ip, owner)

    finally:
        client.close()


def _parse_output(output, name, ip, owner=""):
    """解析 SSH 命令输出。"""
    lines = output.split("\n")

    cpu_sample1 = None
    cpu_sample2 = None
    model_line = ""
    cores_line = ""
    sockets_val = 0
    nproc_val = 0
    mem_total_kb = 0
    mem_avail_kb = 0
    mem_free_kb = 0
    mem_buffers_kb = 0
    mem_cached_kb = 0
    disk_line = ""
    os_pretty = ""
    os_kernel = ""
    tasks_count = 0
    tasks_other = 0
    temp_lines = []

    section = None
    for line in lines:
        if line.startswith("cpu ") and cpu_sample1 is None:
            cpu_sample1 = line
        elif line.startswith("cpu ") and cpu_sample2 is None:
            cpu_sample2 = line
        elif "---CPUINFO---" in line:
            section = "cpuinfo"
            continue
        elif "---CORES---" in line:
            section = "cores"
            continue
        elif "---SOCKETS---" in line:
            section = "sockets"
            continue
        elif "---NPROC---" in line:
            section = "nproc"
            continue
        elif "---MEM---" in line:
            section = "mem"
            continue
        elif "---DISK---" in line:
            section = "disk"
            continue
        elif "---OS---" in line:
            section = "os"
            continue
        elif "---KERNEL---" in line:
            section = "kernel"
            continue
        elif "---TEMP---" in line:
            section = "temp"
            continue
        elif "---TASKS_OTHER---" in line:
            section = "tasks_other"
            continue
        elif "---TASKS---" in line:
            section = "tasks"
            continue

        if section == "cpuinfo" and line.strip():
            model_line = line.strip()
            section = None
        elif section == "cores" and line.strip() and ":" in line:
            cores_line = line.strip()
            section = None
        elif section == "sockets" and line.strip():
            try:
                sockets_val = int(line.strip())
            except ValueError:
                pass
            section = None
        elif section == "nproc" and line.strip():
            try:
                nproc_val = int(line.strip())
            except ValueError:
                pass
            section = None
        elif section == "mem" and line.startswith("MemTotal:"):
            mem_total_kb = _parse_kb(line)
        elif section == "mem" and line.startswith("MemAvailable:"):
            mem_avail_kb = _parse_kb(line)
        elif section == "mem" and line.startswith("MemFree:"):
            mem_free_kb = _parse_kb(line)
        elif section == "mem" and line.startswith("Buffers:"):
            mem_buffers_kb = _parse_kb(line)
        elif section == "mem" and line.startswith("Cached:"):
            mem_cached_kb = _parse_kb(line)
            section = None
        elif section == "disk" and line.strip() and not line.startswith("Filesystem"):
            disk_line = line.strip()
            section = None
        elif section == "os" and line.strip():
            os_pretty = line.strip()
            section = None
        elif section == "kernel" and line.strip():
            os_kernel = line.strip()
            section = None
        elif section == "tasks" and line.strip():
            try:
                tasks_count = int(line.strip())
            except ValueError:
                pass
            section = None
        elif section == "tasks_other" and line.strip():
            try:
                tasks_other = int(line.strip())
            except ValueError:
                pass
            section = None
        elif section == "temp" and line.strip() and ":" in line:
            temp_lines.append(line.strip())

    # 解析 CPU 温度
    cpu_temp = 0.0
    hwmon_keywords = ["k10temp", "coretemp", "cpu", "pkg"]
    thermal_keywords = ["x86_pkg_temp", "cpu", "coretemp", "tcpu", "pkg_temp"]
    # 优先使用的标签：Tctl/package/temp 等，其他视为辅助
    primary_labels = ["tctl", "package", "temp", "core", "cpu", "physical"]
    primary_temps = []
    secondary_temps = []

    for tl in temp_lines:
        if ":" not in tl:
            continue
        ttype, _, tval = tl.partition(":")
        try:
            temp_c = int(tval) / 1000.0
        except (ValueError, TypeError):
            continue

        if ttype.startswith("hwmon_"):
            # 格式: hwmon_<device>_<label>:value
            rest = ttype[6:]  # 去掉 "hwmon_"
            if "_" in rest:
                dev, _, label = rest.partition("_")
            else:
                dev, label = rest, ""
            if not any(kw in dev.lower() for kw in hwmon_keywords):
                continue
            if any(pl in label.lower() for pl in primary_labels):
                primary_temps.append(temp_c)
            else:
                secondary_temps.append(temp_c)
        elif ttype.startswith("thermal_"):
            # 格式: thermal_<type>:value
            tname = ttype[8:]  # 去掉 "thermal_"
            if any(kw in tname.lower() for kw in thermal_keywords):
                primary_temps.append(temp_c)

    if primary_temps:
        cpu_temp = max(primary_temps)
    elif secondary_temps:
        cpu_temp = max(secondary_temps)

    # 解析 CPU 型号
    cpu_model = ""
    if model_line and ":" in model_line:
        cpu_model = model_line.split(":", 1)[1].strip()

    # 解析物理核数
    physical_cores = 0
    if cores_line and ":" in cores_line:
        try:
            cores_per_socket = int(cores_line.split(":")[1].strip())
            if sockets_val > 0:
                physical_cores = cores_per_socket * sockets_val
        except (ValueError, IndexError):
            pass
    logical_cpus = nproc_val

    # 计算 CPU 占用率
    cpu_percent = 0.0
    if cpu_sample1 and cpu_sample2:
        cpu_percent = _calc_cpu_percent(cpu_sample1, cpu_sample2)

    # 解析内存 (来自 /proc/meminfo，单位为 kB)
    mem_total_gb = 0.0
    mem_used_gb = 0.0
    mem_percent = 0.0
    if mem_total_kb > 0:
        mem_total_gb = mem_total_kb / (1024 ** 2)
        # MemAvailable 是内核 3.14+ 才有的字段，老内核用 MemFree+Buffers+Cached 估算
        avail = mem_avail_kb if mem_avail_kb > 0 else (mem_free_kb + mem_buffers_kb + mem_cached_kb)
        mem_used = max(0, mem_total_kb - avail)
        mem_used_gb = mem_used / (1024 ** 2)
        mem_percent = mem_used * 100.0 / mem_total_kb

    # 解析磁盘 (来自 df -B1 /，单位为字节)
    disk_total_gb = 0.0
    disk_used_gb = 0.0
    disk_percent = 0.0
    if disk_line:
        parts = disk_line.split()
        if len(parts) >= 4:
            try:
                disk_total = int(parts[1])
                disk_used = int(parts[2])
                disk_total_gb = disk_total / (1024 ** 3)
                disk_used_gb = disk_used / (1024 ** 3)
                if disk_total > 0:
                    disk_percent = disk_used * 100.0 / disk_total
            except (ValueError, IndexError):
                pass

    return {
        "name": name,
        "ip": ip,
        "owner": owner,
        "online": True,
        "cpu_model": cpu_model,
        "cpu_year": _get_cpu_year(cpu_model),
        "physical_cores": physical_cores,
        "logical_cpus": logical_cpus,
        "cpu_percent": round(cpu_percent, 1),
        "mem_total_gb": round(mem_total_gb, 1),
        "mem_used_gb": round(mem_used_gb, 1),
        "mem_percent": round(mem_percent, 1),
        "disk_total_gb": round(disk_total_gb, 1),
        "disk_used_gb": round(disk_used_gb, 1),
        "disk_percent": round(disk_percent, 1),
        "os_release": os_pretty or "",
        "os_kernel": os_kernel or "",
        "tasks_count": tasks_count,
        "tasks_other": tasks_other,
        "cpu_temp": round(cpu_temp, 1),
    }


def _get_cpu_year(model):
    """根据 CPU 型号返回上市年份，未匹配返回空字符串。"""
    import re
    m = model.upper()

    # Intel Xeon E3/E5/E7 — 优先按 V 版本号匹配
    if re.search(r"E[357]-\d{4}\s*V4", m):
        return 2016  # Broadwell-EP/EX
    if re.search(r"E[357]-\d{4}\s*V3", m):
        return 2014  # Haswell-EP/EX
    if re.search(r"E[357]-\d{4}\s*V2", m):
        return 2013  # Ivy Bridge-EP/EX
    if re.search(r"E[357]-\d{4}", m):
        return 2012  # Sandy Bridge-EP (no V suffix)

    # Intel Xeon Scalable (Platinum/Gold/Silver/Bronze)
    # 1st gen: Skylake-SP  8100-8200 range
    if re.search(r"PLATINUM\s*8[01]\d{2}", m):
        return 2017  # Skylake-SP
    # 2nd gen: Cascade Lake  8200-8200 range
    if re.search(r"PLATINUM\s*8[2-5]\d{2}", m):
        return 2019  # Cascade Lake
    # 3rd gen: Ice Lake  8300 range
    if re.search(r"PLATINUM\s*8[3-5]\d{2}", m):
        return 2021  # Ice Lake
    # 4th gen: Sapphire Rapids  8400 range
    if re.search(r"PLATINUM\s*8[4-5]\d{2}", m):
        return 2023  # Sapphire Rapids

    if re.search(r"GOLD\s*[56]\d{3}", m) or re.search(r"SILVER\s*[45]\d{3}", m):
        return 2017
    if re.search(r"GOLD\s*6[2-5]\d{2}", m) or re.search(r"SILVER\s*4[2-5]\d{2}", m):
        return 2019
    if re.search(r"GOLD\s*6[3-5]\d{2}", m) or re.search(r"SILVER\s*4[3-5]\d{2}", m):
        return 2021
    if re.search(r"GOLD\s*5[4-5]\d{2}", m) or re.search(r"SILVER\s*4[5-6]\d{2}", m):
        return 2023

    # AMD EPYC
    if re.search(r"EPYC\s*7[0-4]\d{2}", m):
        return 2017  # Naples
    if re.search(r"EPYC\s*7[5-7]\d{2}", m):
        return 2019  # Rome
    if re.search(r"EPYC\s*7[8-9]\d{2}", m) or re.search(r"EPYC\s*7[5-7][A-Z]\d", m):
        return 2021  # Milan
    if re.search(r"EPYC\s*9\d{3}", m):
        return 2022  # Genoa

    # Intel Core i3/i5/i7/i9 generations
    gen_match = re.search(r"CORE.*?I[3579][- ](\d{1,2})\d{3}", m)
    if gen_match:
        gen = int(gen_match.group(1))
        if 13 <= gen <= 14:
            return 2023
        if gen == 12:
            return 2021
        if 10 <= gen <= 11:
            return 2020
        if 8 <= gen <= 9:
            return 2018
        if gen == 7:
            return 2017
        if gen == 6:
            return 2015
        if gen == 4:
            return 2014
        if gen == 3:
            return 2012
        if gen == 2:
            return 2011
        return 2010

    return ""


def _parse_kb(line):
    """从 /proc/meminfo 行提取数值（单位 kB）。"""
    try:
        return int(line.split(":")[1].strip().split()[0])
    except (IndexError, ValueError):
        return 0


def _calc_cpu_percent(sample1, sample2):
    """根据两次 /proc/stat cpu 行计算 CPU 使用率。"""
    cols1 = sample1.split()
    cols2 = sample2.split()
    # /proc/stat cpu line: cpu user nice system idle iowait irq softirq steal ...
    # 取前 8 个字段：user nice system idle iowait irq softirq steal
    try:
        fields1 = [int(x) for x in cols1[1:8]]
        fields2 = [int(x) for x in cols2[1:8]]
    except (ValueError, IndexError):
        return 0.0

    total1 = sum(fields1)
    total2 = sum(fields2)
    idle1 = fields1[3]
    idle2 = fields2[3]

    delta_total = total2 - total1
    delta_idle = idle2 - idle1
    if delta_total == 0:
        return 0.0
    return 100.0 * (1.0 - delta_idle / delta_total)


def collect_disks(server_entry, ssh_conf):
    """SSH 到指定服务器，采集磁盘和分区信息。"""
    import re
    ip = server_entry["ip"]
    client = paramiko.SSHClient()
    client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    try:
        _ssh_connect(client, ip,
            server_entry.get("port", ssh_conf.get("port", 22)),
            server_entry.get("username", ssh_conf["username"]),
            server_entry.get("password", ssh_conf["password"]),
            server_entry.get("timeout", ssh_conf.get("timeout", 5)))
        cmd = (
            "echo '---LSBLK---'; "
            "out=$(lsblk -P -o NAME,SIZE,TYPE,MOUNTPOINT,FSTYPE,ROTA,MODEL,PKNAME --bytes 2>&1); "
            "if echo \"$out\" | grep -q 'unknown column'; then "
            "  lsblk -P -o NAME,SIZE,TYPE,MOUNTPOINT,FSTYPE,ROTA,MODEL --bytes 2>/dev/null; "
            "else echo \"$out\"; fi; "
            "echo '---DF---'; "
            "df -B1 -x tmpfs -x devtmpfs -x squashfs -x overlay 2>/dev/null | tail -n+2"
        )
        stdin, stdout, stderr = client.exec_command(cmd)
        output = stdout.read().decode("utf-8", errors="replace")
        return _parse_disks_output(output)
    except Exception as e:
        return {"disks": [], "error": _classify_error(e)}
    finally:
        client.close()


def _parse_disks_output(output):
    """解析 lsblk -P 和 df 命令输出。"""
    import re

    # 阶段 1: 解析 lsblk 输出
    lsblk_entries = []
    df_map = {}  # mountpoint -> (used_bytes, avail_bytes, percent)

    section = None
    for line in output.split("\n"):
        if "---LSBLK---" in line:
            section = "lsblk"
            continue
        elif "---DF---" in line:
            section = "df"
            continue

        if section == "lsblk" and line.strip():
            # 解析 NAME="val" SIZE="val" ... 格式
            entry = {}
            for m in re.finditer(r'(\w+)="(.*?)"', line):
                entry[m.group(1)] = m.group(2)
            if "NAME" in entry:
                lsblk_entries.append(entry)

        elif section == "df" and line.strip():
            parts = line.split()
            if len(parts) >= 6:
                # df -B1 输出: Filesystem 1B-blocks Used Available Use% Mounted
                mountpoint = parts[5]
                try:
                    used = int(parts[2])
                    avail = int(parts[3])
                    pct_str = parts[4].rstrip("%")
                    percent = float(pct_str) if pct_str != "-" else 0.0
                    df_map[mountpoint] = (used, avail, percent)
                except (ValueError, IndexError):
                    pass

    # 阶段 2: 构建 disk 列表，按 PKNAME 建立父子关系
    disks = []          # TYPE=disk 且非循环/ROM
    partitions = []      # TYPE=part/lvm，需要归属到 disk
    name_to_disk = {}    # NAME -> disk dict

    for entry in lsblk_entries:
        name = entry.get("NAME", "")
        etype = entry.get("TYPE", "")
        pkname = entry.get("PKNAME", "")

        if etype == "rom" or etype == "loop":
            continue

        try:
            size_bytes = int(entry.get("SIZE", 0))
        except ValueError:
            size_bytes = 0
        size_gb = round(size_bytes / (1024 ** 3), 1)

        rota = entry.get("ROTA", "0")
        is_ssd = (rota == "0")

        if etype == "disk":
            disk = {
                "name": name,
                "size_gb": size_gb,
                "model": entry.get("MODEL", ""),
                "is_ssd": is_ssd,
                "partitions": [],
            }
            disks.append(disk)
            name_to_disk[name] = disk
        else:
            # part, lvm 等
            mountpoint = entry.get("MOUNTPOINT", "")
            fstype = entry.get("FSTYPE", "")
            used_gb = 0.0
            avail_gb = 0.0
            percent = 0.0

            if mountpoint and mountpoint in df_map:
                used_bytes, avail_bytes, pct = df_map[mountpoint]
                used_gb = round(used_bytes / (1024 ** 3), 1)
                avail_gb = round(avail_bytes / (1024 ** 3), 1)
                percent = round(pct, 1)
            elif mountpoint == "[SWAP]":
                pass

            part = {
                "name": name,
                "size_gb": size_gb,
                "fstype": fstype,
                "mountpoint": mountpoint,
                "used_gb": used_gb,
                "avail_gb": avail_gb,
                "percent": percent,
                "pkname": pkname,
                "_type": etype,
            }
            partitions.append(part)

    # 阶段 3: 将分区归属到对应的 disk
    # 优先使用 PKNAME（如果存在），回退到命名规则
    import re
    for part in partitions:
        matched = False
        pname = part["name"]
        pkname = part.pop("pkname", "")

        # 方法1: 直接 PKNAME 匹配
        if pkname and pkname in name_to_disk:
            name_to_disk[pkname]["partitions"].append(part)
            matched = True
        elif pkname:
            # LVM 卷的 pkname 可能是另一个分区（如 nvme1n1p3），
            # 需要找到该分区所属的 disk
            for disk_name, disk in name_to_disk.items():
                for existing in disk["partitions"]:
                    if existing["name"] == pkname:
                        disk["partitions"].append(part)
                        matched = True
                        break
                if matched:
                    break

        # 方法2: 命名规则回退
        if not matched:
            for disk_name in sorted(name_to_disk.keys(), key=lambda n: -len(n)):
                if pname == disk_name:
                    continue
                if pname.startswith(disk_name):
                    suffix = pname[len(disk_name):]
                    if re.match(r'^(p?\d+)$', suffix):
                        name_to_disk[disk_name]["partitions"].append(part)
                        matched = True
                        break

        # 方法3: LVM 卷——查找有 LVM2_member PV 的磁盘，归入其下
        if not matched and part.get("_type") == "lvm":
            for disk_name, disk in name_to_disk.items():
                has_pv = any(p["fstype"] == "LVM2_member" for p in disk["partitions"])
                if has_pv:
                    disk["partitions"].append(part)
                    matched = True
                    break

        if not matched:
            fake_disk = {
                "name": pname,
                "size_gb": part["size_gb"],
                "model": "",
                "is_ssd": False,
                "partitions": [part],
            }
            disks.append(fake_disk)
            name_to_disk[pname] = fake_disk

    # 计算每块磁盘的"健康度"（基于分区最高使用率）
    for disk in disks:
        max_pct = 0.0
        for p in disk["partitions"]:
            if p["percent"] > max_pct:
                max_pct = p["percent"]
        if max_pct > 95:
            disk["health"] = "warning"   # 红色警告
        elif max_pct > 80:
            disk["health"] = "caution"   # 黄色注意
        elif disk["partitions"]:
            disk["health"] = "good"      # 绿色健康
        else:
            disk["health"] = "idle"      # 灰色未使用

    # 清理内部字段并排序：SSD 优先，然后按名称
    for disk in disks:
        for p in disk["partitions"]:
            p.pop("_type", None)
            p.pop("pkname", None)
        disk["partitions"].sort(key=lambda p: p["name"])
    disks.sort(key=lambda d: (not d["is_ssd"], d["name"]))

    return {"disks": disks}


def collect_specs(server_entry, ssh_conf):
    """SSH 到指定服务器，采集硬件配置和规格信息。"""
    ip = server_entry["ip"]
    client = paramiko.SSHClient()
    client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    try:
        _ssh_connect(client, ip,
            server_entry.get("port", ssh_conf.get("port", 22)),
            server_entry.get("username", ssh_conf["username"]),
            server_entry.get("password", ssh_conf["password"]),
            server_entry.get("timeout", ssh_conf.get("timeout", 5)))
        cmd = (
            "echo '---LSCPU---'; "
            "lscpu 2>/dev/null; "
            "echo '---CPUINFO---'; "
            "grep 'model name' /proc/cpuinfo 2>/dev/null | head -1; "
            "echo '---HOSTNAME---'; "
            "hostname 2>/dev/null; "
            "echo '---NETWORK---'; "
            "ip -br addr 2>/dev/null; "
            "echo '---MEMBLOCK---'; "
            "lsmem 2>/dev/null | head -5"
        )
        stdin, stdout, stderr = client.exec_command(cmd)
        output = stdout.read().decode("utf-8", errors="replace")
        return _parse_specs_output(output)
    except Exception as e:
        return {"error": _classify_error(e)}
    finally:
        client.close()


def _parse_specs_output(output):
    """解析 lscpu + hostname + network 输出。"""
    section = None
    lscpu_lines = []
    cpuinfo_model = ""
    hostname = ""
    net_lines = []
    mem_lines = []

    for line in output.split("\n"):
        if "---LSCPU---" in line:
            section = "lscpu"
            continue
        elif "---CPUINFO---" in line:
            section = "cpuinfo"
            continue
        elif "---HOSTNAME---" in line:
            section = "hostname"
            continue
        elif "---NETWORK---" in line:
            section = "network"
            continue
        elif "---MEMBLOCK---" in line:
            section = "mem"
            continue
        if section == "lscpu" and line.strip():
            lscpu_lines.append(line.strip())
        elif section == "cpuinfo" and line.strip():
            if not cpuinfo_model:
                cpuinfo_model = line.strip()
        elif section == "hostname" and line.strip():
            if not hostname:
                hostname = line.strip()
        elif section == "network" and line.strip():
            net_lines.append(line.strip())
        elif section == "mem" and line.strip():
            mem_lines.append(line.strip())

    # 解析 lscpu key-value
    info = {}
    for line in lscpu_lines:
        if ":" in line:
            key, _, val = line.partition(":")
            info[key.strip()] = val.strip()

    # 提取关键字段，lscpu 无 Model name 时用 /proc/cpuinfo 回退
    model = info.get("Model name", "") or cpuinfo_model
    if model and ":" in model:
        model = model.split(":", 1)[1].strip()
    cpu_spec = _get_cpu_arch(model)

    return {
        "hostname": hostname,
        "cpu_model": model,
        "architecture": info.get("Architecture", ""),
        "cpu_cores": info.get("CPU(s)", ""),
        "threads_per_core": info.get("Thread(s) per core", ""),
        "cores_per_socket": info.get("Core(s) per socket", ""),
        "sockets": info.get("Socket(s)", ""),
        "cpu_freq_base": info.get("CPU MHz", ""),
        "cpu_freq_max": info.get("CPU max MHz", ""),
        "cpu_freq_min": info.get("CPU min MHz", ""),
        "l1d_cache": info.get("L1d cache", ""),
        "l1i_cache": info.get("L1i cache", ""),
        "l2_cache": info.get("L2 cache", ""),
        "l3_cache": info.get("L3 cache", ""),
        "bogomips": info.get("BogoMIPS", ""),
        "vendor": info.get("Vendor ID", ""),
        "virtualization": info.get("Virtualization", ""),
        "numa_nodes": info.get("NUMA node(s)", ""),
        "op_modes": info.get("CPU op-mode(s)", ""),
        "byte_order": info.get("Byte Order", ""),
        "flags": info.get("Flags", ""),
        "vulnerabilities": info.get("Vulnerability", ""),
        # 从 lscpu 摘要行提取
        "microarch": cpu_spec.get("microarch", ""),
        "ipc_range": cpu_spec.get("ipc_range", ""),
        "ipc_note": cpu_spec.get("note", ""),
        "gen_year": cpu_spec.get("year", ""),
        # 网络
        "network": net_lines,
        # 内存块
        "memory_blocks": mem_lines,
    }


def _get_cpu_arch(model):
    """根据 CPU 型号检测微架构并返回理论 IPC 范围。"""
    import re
    m = model.upper()

    # AMD EPYC
    if "EPYC" in m:
        if re.search(r"9\d{3}", m):
            return {"microarch": "Zen 4 (Genoa/Bergamo)", "ipc_range": "2.5–3.0", "note": "AVX-512", "year": "2023"}
        if re.search(r"7[8-9]\d{2}", m) or re.search(r"7[5-7][A-Z]\d", m):
            return {"microarch": "Zen 3 (Milan)", "ipc_range": "2.2–2.5", "note": "7nm, 19% IPC↑ vs Zen2", "year": "2021"}
        if re.search(r"7[5-7]\d{2}", m):
            return {"microarch": "Zen 2 (Rome)", "ipc_range": "1.8–2.2", "note": "7nm, chiplet", "year": "2019"}
        if re.search(r"7[0-4]\d{2}", m):
            return {"microarch": "Zen 1 (Naples)", "ipc_range": "1.4–1.8", "note": "14nm", "year": "2017"}

    # Intel Xeon Scalable
    if re.search(r"PLATINUM\s*8[4-5]\d{2}", m):
        return {"microarch": "Sapphire Rapids", "ipc_range": "2.0–2.3", "note": "Intel 7, DDR5, PCIe5", "year": "2023"}
    if re.search(r"PLATINUM\s*8[3-5]\d{2}", m):
        return {"microarch": "Ice Lake-SP", "ipc_range": "2.0–2.3", "note": "10nm+, PCIe4", "year": "2021"}
    if re.search(r"PLATINUM\s*8[2-5]\d{2}", m):
        return {"microarch": "Cascade Lake-SP", "ipc_range": "1.8–2.1", "note": "14nm++, DL Boost", "year": "2019"}
    if re.search(r"PLATINUM\s*8[01]\d{2}", m):
        return {"microarch": "Skylake-SP", "ipc_range": "1.7–2.0", "note": "14nm+, AVX-512", "year": "2017"}

    if "GOLD" in m or "SILVER" in m:
        if re.search(r"GOLD\s*[56]\d{3}", m) or re.search(r"SILVER\s*[45]\d{3}", m):
            return {"microarch": "Skylake-SP", "ipc_range": "1.7–2.0", "note": "14nm+", "year": "2017"}
        if re.search(r"GOLD\s*6[2-5]\d{2}", m):
            return {"microarch": "Cascade Lake-SP", "ipc_range": "1.8–2.1", "note": "14nm++", "year": "2019"}
        if re.search(r"GOLD\s*6[3-5]\d{2}", m):
            return {"microarch": "Ice Lake-SP", "ipc_range": "2.0–2.3", "note": "10nm+", "year": "2021"}

    # Intel Xeon E3/E5/E7
    if re.search(r"E[357]-\d{4}\s*V4", m):
        return {"microarch": "Broadwell-EP", "ipc_range": "1.5–1.8", "note": "14nm", "year": "2016"}
    if re.search(r"E[357]-\d{4}\s*V3", m):
        return {"microarch": "Haswell-EP", "ipc_range": "1.4–1.7", "note": "22nm, AVX2", "year": "2014"}
    if re.search(r"E[357]-\d{4}\s*V2", m):
        return {"microarch": "Ivy Bridge-EP", "ipc_range": "1.3–1.5", "note": "22nm", "year": "2013"}
    if re.search(r"E[357]-\d{4}", m):
        return {"microarch": "Sandy Bridge-EP", "ipc_range": "1.2–1.4", "note": "32nm, AVX", "year": "2012"}

    # Intel Core generations
    gen_match = re.search(r"CORE.*?I[3579][- ](\d{1,2})\d{3}", m)
    if gen_match:
        gen = int(gen_match.group(1))
        if gen >= 13:
            return {"microarch": f"Raptor Lake (Gen{gen})", "ipc_range": "2.0–2.5", "note": "Intel 7", "year": "2023"}
        if gen == 12:
            return {"microarch": "Alder Lake (Gen12)", "ipc_range": "1.9–2.3", "note": "Hybrid, DDR5", "year": "2021"}
        if 10 <= gen <= 11:
            return {"microarch": f"Comet/Tiger Lake (Gen{gen})", "ipc_range": "1.7–2.0", "note": "14nm/10nm", "year": "2020"}
        if 8 <= gen <= 9:
            return {"microarch": f"Coffee Lake (Gen{gen})", "ipc_range": "1.6–1.9", "note": "14nm++", "year": "2018"}
        if gen == 7:
            return {"microarch": "Kaby Lake (Gen7)", "ipc_range": "1.5–1.8", "note": "14nm+", "year": "2017"}
        if gen == 6:
            return {"microarch": "Skylake (Gen6)", "ipc_range": "1.5–1.7", "note": "14nm", "year": "2015"}
        if gen == 4:
            return {"microarch": "Haswell (Gen4)", "ipc_range": "1.3–1.5", "note": "22nm", "year": "2014"}
        if gen <= 3:
            return {"microarch": f"Ivy/Sandy Bridge (Gen{gen})", "ipc_range": "1.1–1.3", "note": "22/32nm", "year": "2012"}

    return {"microarch": "", "ipc_range": "", "note": "", "year": ""}


def collect_sync(server_entry, ssh_conf):
    """SSH 到指定服务器，采集时钟、用户、组同步数据。"""
    ip = server_entry["ip"]
    client = paramiko.SSHClient()
    client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    try:
        _ssh_connect(client, ip,
            server_entry.get("port", ssh_conf.get("port", 22)),
            server_entry.get("username", ssh_conf["username"]),
            server_entry.get("password", ssh_conf["password"]),
            server_entry.get("timeout", ssh_conf.get("timeout", 5)))
        cmd = (
            "echo '---CLOCK---'; "
            "echo \"unixtime=$(date +%s) tz=$(date +%Z) isotime=$(date -Iseconds)\"; "
            "echo '---USERS---'; "
            "awk -F: '$3>=1000 && $3<60000 {print $1\":\"$3\":\"$4}' /etc/passwd 2>/dev/null; "
            "echo '---GROUPS---'; "
            "awk -F: '$3>=1000 && $3<60000 {print $1\":\"$3}' /etc/group 2>/dev/null"
        )
        stdin, stdout, stderr = client.exec_command(cmd)
        output = stdout.read().decode("utf-8", errors="replace")
        return _parse_sync_output(output)
    except Exception as e:
        return {"error": _classify_error(e)}
    finally:
        client.close()


def _parse_sync_output(output):
    """解析时钟/用户/组同步数据。"""
    section = None
    clock = {}
    users = []   # [{name, uid, gid}]
    groups = []  # [{name, gid}]

    for line in output.split("\n"):
        if "---CLOCK---" in line:
            section = "clock"
            continue
        elif "---USERS---" in line:
            section = "users"
            continue
        elif "---GROUPS---" in line:
            section = "groups"
            continue

        if section == "clock" and line.strip():
            for part in line.strip().split():
                if "=" in part:
                    k, _, v = part.partition("=")
                    clock[k] = v
        elif section == "users" and line.strip() and ":" in line:
            parts = line.strip().split(":")
            if len(parts) >= 3:
                users.append({"name": parts[0], "uid": parts[1], "gid": parts[2]})
        elif section == "groups" and line.strip() and ":" in line:
            parts = line.strip().split(":")
            if len(parts) >= 2:
                groups.append({"name": parts[0], "gid": parts[1]})

    return {
        "clock_unixtime": clock.get("unixtime", ""),
        "clock_tz": clock.get("tz", ""),
        "clock_isotime": clock.get("isotime", ""),
        "users": users,
        "groups": groups,
    }
