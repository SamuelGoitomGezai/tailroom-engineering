#!/usr/bin/env bash
# The two disposable Lima guests must already be set up as in docs/TCP.md.
set -euo pipefail
out=local-tcp
case "${1:-direct}" in
    direct) net=tailpair; start=0 ;;
    bridge) net=tailwire; start=10 ;;
    *) exit 2 ;;
esac
if [[ -e "$out/$start.json" ]]; then
    echo "Preserve the existing series and start with a fresh directory." >&2
    exit 2
fi
mkdir -p "$out"
guest() { limactl shell --workdir=/tmp/app "tr-$1" "${@:2}"; }
set_link() {
    guest "$1" sudo ip netns exec "$net" tc qdisc replace dev tailvx root netem limit "$2" delay 5ms rate 20mbit loss random "$3%"
}
trial() {
    local run=$((start+$1))
    echo "$run: $2 packets, $3, loss $4%/$5%"
    set_link client "$2" "$4"
    set_link server "$2" "$5"
    guest client bash -c 'sudo ip netns exec tailpair runuser -u "$(id -un)" -- /tmp/env/bin/python -m serving.tcp_trial "$@"' sh "$run" "$3" > "$out/$run.json"
}
trial 0 80 quiet 0 0
trial 1 20 load 0 0
trial 2 80 load 0 0
trial 3 80 load 0 0
trial 4 20 load 0 0
trial 5 20 load 0 0
trial 6 80 load 0 0
trial 7 80 quiet 6 0
trial 8 80 quiet 0 6
trial 9 20 quiet 0 0
guest server cat /tmp/server.dat > "$out/server.jsonl"
