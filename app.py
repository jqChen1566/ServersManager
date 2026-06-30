import json
import time
import threading

from flask import Flask, jsonify, render_template

import collector

app = Flask(__name__)

config_path = "config.json"
with open(config_path, "r") as f:
    config = json.load(f)

_cache = {"data": None, "timestamp": 0}
_lock = threading.Lock()
_refreshing = False

# 子页面缓存：gaussian / orca / other
_sub_caches = {}
_sub_locks = {}

# 任务变更追踪
_prev_gaussian = {}   # {(ip, pid): inp_file}
_prev_orca = {}       # {ip: count}
_notifications = []   # [{type, ip, owner, msg, time}]
_notify_lock = threading.Lock()


def load_config():
    global config
    with open(config_path, "r") as f:
        config = json.load(f)


def build_response(data):
    server_list = [v for k, v in data.items()]
    return {
        "servers": server_list,
        "last_updated": time.strftime("%Y-%m-%d %H:%M:%S"),
        "next_poll": config.get("polling_interval", 10),
    }


def background_refresh():
    """后台刷新缓存，永不阻塞用户请求。"""
    global _cache, _refreshing, config
    load_config()
    data = collector.collect_all(config)
    response = build_response(data)
    with _lock:
        _cache["data"] = response
        _cache["timestamp"] = time.time()
        _refreshing = False


def maybe_refresh():
    """如果缓存过期且没有正在进行的刷新，启动后台刷新。"""
    global _refreshing
    interval = config.get("polling_interval", 10)
    with _lock:
        now = time.time()
        stale = now - _cache["timestamp"] >= interval
        if not stale or _refreshing:
            return
        _refreshing = True
    t = threading.Thread(target=background_refresh, daemon=True)
    t.start()


@app.route("/")
def index():
    return render_template("dashboard.html",
                           polling_interval=config.get("polling_interval", 10))


@app.route("/api/status")
def api_status():
    maybe_refresh()
    with _lock:
        if _cache["data"] is None:
            return jsonify({"servers": [], "last_updated": "加载中...", "next_poll": config.get("polling_interval", 10)})
        return jsonify(_cache["data"])


@app.route("/top/<ip>")
def top_page(ip):
    srv = collector.find_server(config, ip)
    name = srv.get("name") or ip if srv else ip
    owner = srv.get("owner", "") if srv else ""
    return render_template("top.html", ip=ip, name=name, owner=owner)


@app.route("/api/top/<ip>")
def api_top(ip):
    load_config()
    srv = collector.find_server(config, ip)
    if not srv:
        return jsonify({"error": "服务器未找到", "output": "", "tasks": []})
    ssh_conf = config["ssh"]
    output = collector.run_top(srv, ssh_conf)
    tasks = collector.list_tasks(srv, ssh_conf)
    return jsonify({"output": output, "ip": ip, "tasks": tasks})


def _cached_endpoint(name, collect_func):
    """通用缓存端点：始终返回缓存数据，永不阻塞。"""
    defaults = {"gaussian": {"tasks": []}, "orca": {"servers": []}, "other": {"tasks": []}, "disks": {"servers": []}, "specs": {"servers": []}, "sync": {"servers": []}}
    if name not in _sub_caches:
        _sub_caches[name] = {"data": defaults.get(name, {}), "timestamp": 0}
        _sub_locks[name] = threading.Lock()
    with _sub_locks[name]:
        data = _sub_caches[name].get("data")
    return jsonify(data if data is not None else defaults.get(name, {}))


def _background_sub_refresh(name, collect_func):
    """后台持续刷新子页面缓存。"""
    if name not in _sub_locks:
        _sub_locks[name] = threading.Lock()
        _sub_caches[name] = {"data": None, "timestamp": 0}
    while True:
        time.sleep(10)
        try:
            data = collect_func()
            with _sub_locks[name]:
                _sub_caches[name] = {"data": data, "timestamp": time.time()}
        except Exception as e:
            print(f"Background refresh {name} error: {e}", flush=True)


def _collect_gaussian_all():
    """采集所有服务器的 Gaussian/ORCA 任务。"""
    load_config()
    ssh_conf = config["ssh"]
    ssh_servers = [s for s in config["servers"] if s.get("method", "ssh") == "ssh"]
    all_tasks = []

    def _collect_one(srv):
        tasks = collector.list_tasks(srv, ssh_conf)
        result = []
        for t in tasks:
            name = t.get("name", "").lower()
            if "orca" in name:
                t["type"] = "ORCA"
            else:
                t["type"] = "Gaussian"
            t["server_ip"] = srv["ip"]
            t["server_owner"] = srv.get("owner", "")
            result.append(t)
        return result

    from concurrent.futures import ThreadPoolExecutor, as_completed
    with ThreadPoolExecutor(max_workers=len(ssh_servers)) as executor:
        futures = {executor.submit(_collect_one, s): s for s in ssh_servers}
        for future in as_completed(futures):
            try:
                all_tasks.extend(future.result(timeout=90))
            except Exception:
                pass

    # 检测已完成的 Gaussian 任务
    global _prev_gaussian, _notifications
    curr = {}
    for t in all_tasks:
        key = (t["server_ip"], t["pid"])
        curr[key] = t
    if _prev_gaussian:
        for key, prev_t in _prev_gaussian.items():
            if key not in curr:
                ip, pid = key
                inp = prev_t.get("inp_file", "") if isinstance(prev_t, dict) else (prev_t or "")
                cwd = prev_t.get("cwd", "") if isinstance(prev_t, dict) else ""
                owner = ""
                for s in ssh_servers:
                    if s["ip"] == ip:
                        owner = s.get("owner", "")
                        break
                with _notify_lock:
                    _notifications.append({
                        "type": "gaussian",
                        "server": ip,
                        "owner": owner,
                        "pid": pid,
                        "inp_file": inp,
                        "cwd": cwd,
                        "msg": f"Gaussian 完成: {inp or cwd}",
                        "time": time.strftime("%H:%M:%S"),
                    })
    _prev_gaussian = curr
    return {"tasks": all_tasks}


@app.route("/api/gaussian")
def api_gaussian():
    return _cached_endpoint("gaussian", _collect_gaussian_all)


def _collect_other_all():
    """采集所有服务器的"其他"重 CPU 进程。"""
    load_config()
    ssh_conf = config["ssh"]
    ssh_servers = [s for s in config["servers"] if s.get("method", "ssh") == "ssh"]
    all_tasks = []

    def _collect_one(srv):
        result = []
        try:
            ip = srv["ip"]
            owner = srv.get("owner", "")
            srv_user = srv.get("username", ssh_conf["username"])
            cmd = (
                "ps -eo pid,comm,pcpu,rss,time,user --no-headers 2>/dev/null | "
                "awk '$3>800' | "
                "grep -viE 'l[0-9]+\\.exe|\\borca\\b' | "
                "while read pid comm pcpu rss time user; do "
                "  cwd=$(readlink -f /proc/$pid/cwd 2>/dev/null); "
                "  echo \"$pid|$comm|$pcpu|$rss|$time|$user|${cwd:-?}\"; "
                "done"
            )
            (stdin, stdout, stderr), cl = _exec_ssh(srv, ssh_conf, cmd)
            output = stdout.read().decode("utf-8", errors="replace").strip()
            cl.close()
            if output:
                for line in output.split("\n"):
                    parts = line.split("|")
                    if len(parts) >= 7 and parts[5] == srv_user:
                        try:
                            mem_gb = int(parts[3]) / (1024 * 1024)
                        except ValueError:
                            mem_gb = 0.0
                        try:
                            cpu_pct = float(parts[2])
                        except ValueError:
                            cpu_pct = 0.0
                        result.append({
                            "server_ip": ip, "server_owner": owner,
                            "pid": parts[0], "name": parts[1],
                            "cpu_pct": cpu_pct,
                            "mem_gb": round(mem_gb, 2),
                            "cpu_time": parts[4], "user": parts[5],
                            "cwd": parts[6],
                        })
        except Exception:
            pass
        return result

    from concurrent.futures import ThreadPoolExecutor, as_completed
    with ThreadPoolExecutor(max_workers=len(ssh_servers)) as executor:
        futures = {executor.submit(_collect_one, s): s for s in ssh_servers}
        for future in as_completed(futures):
            try:
                all_tasks.extend(future.result(timeout=90))
            except Exception:
                pass
    return {"tasks": all_tasks}


@app.route("/api/other")
def api_other():
    return _cached_endpoint("other", _collect_other_all)


def _exec_ssh(srv, ssh_conf, cmd):
    import paramiko
    client = paramiko.SSHClient()
    client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    try:
        t = srv.get("timeout", ssh_conf.get("timeout", 5))
        client.connect(
            hostname=srv["ip"],
            port=srv.get("port", ssh_conf.get("port", 22)),
            username=srv.get("username", ssh_conf["username"]),
            password=srv.get("password", ssh_conf["password"]),
            timeout=t, banner_timeout=t, auth_timeout=t,
        )
        return client.exec_command(cmd), client
    except Exception:
        client.close()
        raise


def _collect_disks_all():
    """采集所有服务器的磁盘和分区信息。"""
    load_config()
    ssh_conf = config["ssh"]
    ssh_servers = [s for s in config["servers"] if s.get("method", "ssh") == "ssh"]
    all_results = []

    def _collect_one(srv):
        try:
            data = collector.collect_disks(srv, ssh_conf)
            data["server_ip"] = srv["ip"]
            data["server_owner"] = srv.get("owner", "")
            data["server_name"] = srv.get("name") or srv["ip"]
            return data
        except Exception as e:
            return {
                "server_ip": srv["ip"],
                "server_owner": srv.get("owner", ""),
                "server_name": srv.get("name") or srv["ip"],
                "disks": [],
                "error": str(e),
            }

    from concurrent.futures import ThreadPoolExecutor, as_completed
    with ThreadPoolExecutor(max_workers=len(ssh_servers)) as executor:
        futures = {executor.submit(_collect_one, s): s for s in ssh_servers}
        for future in as_completed(futures):
            try:
                all_results.append(future.result(timeout=90))
            except Exception:
                pass

    # 按 IP 最后一段倒序排列（如 192.168.1.101 排在 192.168.1.85 前面）
    all_results.sort(key=lambda s: int(s["server_ip"].split(".")[-1]), reverse=True)

    return {"servers": all_results}


@app.route("/api/disks")
def api_disks():
    return _cached_endpoint("disks", _collect_disks_all)


def _collect_specs_all():
    """采集所有服务器的硬件配置信息。"""
    load_config()
    ssh_conf = config["ssh"]
    ssh_servers = [s for s in config["servers"] if s.get("method", "ssh") == "ssh"]
    all_results = []

    def _collect_one(srv):
        try:
            data = collector.collect_specs(srv, ssh_conf)
            data["server_ip"] = srv["ip"]
            data["server_owner"] = srv.get("owner", "")
            data["server_name"] = srv.get("name") or srv["ip"]
            return data
        except Exception as e:
            return {"server_ip": srv["ip"], "server_owner": srv.get("owner", ""),
                    "error": str(e)}

    from concurrent.futures import ThreadPoolExecutor, as_completed
    with ThreadPoolExecutor(max_workers=len(ssh_servers)) as executor:
        futures = {executor.submit(_collect_one, s): s for s in ssh_servers}
        for future in as_completed(futures):
            try:
                all_results.append(future.result(timeout=90))
            except Exception:
                pass

    all_results.sort(key=lambda s: int(s["server_ip"].split(".")[-1]), reverse=True)
    return {"servers": all_results}


@app.route("/api/specs")
def api_specs():
    return _cached_endpoint("specs", _collect_specs_all)


def _collect_sync_all():
    """采集所有服务器的时钟/用户/组同步数据。"""
    load_config()
    ssh_conf = config["ssh"]
    ssh_servers = [s for s in config["servers"] if s.get("method", "ssh") == "ssh"]
    all_results = []

    def _collect_one(srv):
        try:
            data = collector.collect_sync(srv, ssh_conf)
            data["server_ip"] = srv["ip"]
            data["server_owner"] = srv.get("owner", "")
            return data
        except Exception as e:
            return {"server_ip": srv["ip"], "server_owner": srv.get("owner", ""), "error": str(e)}

    from concurrent.futures import ThreadPoolExecutor, as_completed
    with ThreadPoolExecutor(max_workers=len(ssh_servers)) as executor:
        futures = {executor.submit(_collect_one, s): s for s in ssh_servers}
        for future in as_completed(futures):
            try:
                all_results.append(future.result(timeout=90))
            except Exception:
                pass

    all_results.sort(key=lambda s: int(s["server_ip"].split(".")[-1]), reverse=True)
    return {"servers": all_results}


@app.route("/api/sync")
def api_sync():
    return _cached_endpoint("sync", _collect_sync_all)


def _collect_orca_all():
    """采集所有服务器的 ORCA 进程数。"""
    load_config()
    ssh_conf = config["ssh"]
    ssh_servers = [s for s in config["servers"] if s.get("method", "ssh") == "ssh"]
    summary = []

    def _collect_one(srv):
        try:
            tasks = collector.list_tasks(srv, ssh_conf)
            orca_count = sum(1 for t in tasks if t.get("name", "").lower() == "orca")
        except Exception:
            orca_count = 0
        return {
            "ip": srv["ip"], "owner": srv.get("owner", ""),
            "name": srv.get("name", ""), "orca_procs": orca_count,
        }

    from concurrent.futures import ThreadPoolExecutor, as_completed
    with ThreadPoolExecutor(max_workers=len(ssh_servers)) as executor:
        futures = {executor.submit(_collect_one, s): s for s in ssh_servers}
        for future in as_completed(futures):
            try:
                summary.append(future.result(timeout=90))
            except Exception:
                pass

    # 检测 ORCA 进程减少
    global _prev_orca, _notifications
    curr = {}
    for s in summary:
        if s["orca_procs"] > 0:
            curr[s["ip"]] = s["orca_procs"]
    if _prev_orca:
        for ip, prev_count in _prev_orca.items():
            new_count = curr.get(ip, 0)
            if new_count < prev_count:
                owner = ""
                for s in summary:
                    if s["ip"] == ip:
                        owner = s.get("owner", "")
                        break
                diff = prev_count - new_count
                with _notify_lock:
                    _notifications.append({
                        "type": "orca",
                        "server": ip,
                        "owner": owner,
                        "msg": f"ORCA 进程减少: {diff} 个进程 (剩余 {new_count})",
                        "time": time.strftime("%H:%M:%S"),
                    })
    _prev_orca = curr
    return {"servers": summary}


@app.route("/api/orca")
def api_orca():
    return _cached_endpoint("orca", _collect_orca_all)


@app.route("/api/notifications")
def api_notifications():
    """返回最近的任务完成通知。"""
    global _notifications
    with _notify_lock:
        msgs = list(_notifications)
        _notifications = []
    return jsonify({"notifications": msgs})


# 启动时预加载所有缓存
def startup_prefill():
    time.sleep(0.5)
    background_refresh()
    # 预加载子页面缓存
    for name, func in [("gaussian", _collect_gaussian_all), ("orca", _collect_orca_all), ("other", _collect_other_all), ("disks", _collect_disks_all), ("specs", _collect_specs_all), ("sync", _collect_sync_all)]:
        try:
            data = func()
            with _sub_locks[name]:
                _sub_caches[name] = {"data": data, "timestamp": time.time()}
        except Exception:
            pass


def _start_sub_refresh():
    for name, func in [("gaussian", _collect_gaussian_all), ("orca", _collect_orca_all), ("other", _collect_other_all), ("disks", _collect_disks_all), ("specs", _collect_specs_all), ("sync", _collect_sync_all)]:
        t = threading.Thread(target=_background_sub_refresh, args=(name, func), daemon=True)
        t.start()

if __name__ == "__main__":
    t = threading.Thread(target=startup_prefill, daemon=True)
    t.start()
    _start_sub_refresh()
    app.run(host="0.0.0.0", port=5000, debug=False)
