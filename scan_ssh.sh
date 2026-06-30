#!/bin/bash
# 快速扫描局域网段 SSH 端口
# 用法: ./scan_ssh.sh [network_prefix]
# 示例: ./scan_ssh.sh 192.168.1

NETWORK="${1:-192.168.1}"
TIMEOUT=2
PARALLEL=100

echo "扫描 ${NETWORK}.0/24 网段 SSH 端口..."
echo "================================"

check_ssh() {
    local ip="$1"
    if timeout "$TIMEOUT" bash -c "echo >/dev/tcp/${ip}/22" 2>/dev/null; then
        echo "$ip"
    fi
}

count=0
for i in $(seq 1 254); do
    check_ssh "${NETWORK}.${i}" &
    ((count++))
    if ((count % PARALLEL == 0)); then
        wait
    fi
done
wait

echo "================================"
echo "扫描完成"
