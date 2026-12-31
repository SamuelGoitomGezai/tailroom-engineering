#!/usr/bin/env bash
# Run from the checkout inside a disposable Linux VM, with the venv activated.
set -euo pipefail
[[ $(uname) == Linux && $EUID -ne 0 && -n ${VIRTUAL_ENV:-} ]]
for binary in ip tc ethtool netserver irtt flent fping curl; do command -v "$binary" >/dev/null; done
python -c 'from serving.network_lab import cases; cases()'
out=$(mktemp -d "$PWD/local-network-XXXXXXXX")
echo "Recording in $out"
left=tail-client-$$
right=tail-target-$$
ns() { sudo ip netns exec "$1" runuser -u "$(id -un)" -- env PATH="$PATH" "${@:2}"; }
cleanup() {
    for name in "$left" "$right"; do
        sudo ip netns pids "$name" 2>/dev/null | xargs -r sudo kill || true
        sudo ip netns del "$name" || true
    done
}
sudo ip netns add "$left"
trap cleanup EXIT
sudo ip netns add "$right"
sudo ip link add a$$ netns "$left" type veth peer name b$$ netns "$right"
for name in "$left" "$right"; do
    if [[ "$name" = "$left" ]]; then nic=a$$; addr=192.0.2.1; else nic=b$$; addr=192.0.2.2; fi
    sudo ip -n "$name" link set lo up
    sudo ip -n "$name" link set "$nic" name link0
    sudo ip -n "$name" addr add "$addr/30" dev link0
    sudo ip -n "$name" link set link0 up
    sudo ip netns exec "$name" ethtool -K link0 gro off gso off tso off >/dev/null
done
ns "$right" netserver -4 -L 192.0.2.2
ns "$right" irtt server >"$out/irtt.log" 2>&1 &
ns "$right" python -m uvicorn serving.network_lab:LAB --host 192.0.2.2 --port 8000 --no-access-log >"$out/api.log" 2>&1 &
ns "$left" curl --noproxy '*' --retry 6 --retry-delay 1 --retry-connrefused -fsS http://192.0.2.2:8000/ready
echo
i=0
for condition in idle:80 rrul:80 rrul:20 rrul:20 rrul:80 rrul:80 rrul:20 idle:20; do
    cap=${condition#*:}
    for name in "$left" "$right"; do
        sudo ip netns exec "$name" tc qdisc replace dev link0 root netem limit "$cap" delay 5ms rate 20mbit
        sudo ip netns exec "$name" tc qdisc show dev link0
    done
    ns "$left" python -m serving.network_lab "$cap" "${condition%:*}" "$out/$i.json.gz"
    i=$((i+1))
done
