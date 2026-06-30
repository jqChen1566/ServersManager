#!/bin/bash
# 扫描局域网段 — 先 ping 存活，再检测 SSH 端口
# 用法: ./scan_network.sh [network_prefix] [ssh_port]
# 示例: ./scan_network.sh 192.168.1 22

NETWORK="${1:-192.168.1}"
TIMEOUT=1
SSH_PORT="${2:-22}"
PARALLEL=50

echo "正在扫描 ${NETWORK}.0/24 网段..."
echo "================================"

# 临时文件存放存活 IP
LIVE_IPS=$(mktemp)

# --- 阶段1: ping 扫描 ---
scan_ip() {
    local ip="$1"
    if ping -c 1 -W "$TIMEOUT" "$ip" &>/dev/null; then
        echo "$ip" >> "$LIVE_IPS"
    fi
}

count=0
for i in $(seq 1 254); do
    scan_ip "${NETWORK}.${i}" &
    ((count++))
    if ((count % PARALLEL == 0)); then
        wait
    fi
done
wait

# --- 阶段2: SSH 端口检测 ---
check_ssh() {
    local ip="$1"
    if timeout "$TIMEOUT" bash -c "echo >/dev/tcp/${ip}/${SSH_PORT}" 2>/dev/null; then
        echo "[SSH OPEN] $ip"
    else
        echo "[UP]        $ip  (SSH 关闭)"
    fi
}

echo ""
echo "发现 $(wc -l < "$LIVE_IPS") 台存活主机，正在检测 SSH..."
echo "-----------------------------"

if [[ -s "$LIVE_IPS" ]]; then
    while IFS= read -r ip; do
        check_ssh "$ip" &
    done < "$LIVE_IPS"
    wait
fi

rm -f "$LIVE_IPS"
echo "================================"
echo "扫描完成"
