#!/usr/bin/env bash
# Only on two disposable Linux guests on the same isolated virtual segment.
set -euo pipefail
[[ $EUID == 0 && $# == 3 ]] || { echo "usage: sudo bash scripts/tcp_link.sh client|server LOCAL_IP PEER_IP"; exit 2; }
case "$1" in
    client) id=1 ;;
    server) id=2 ;;
    *) exit 2 ;;
esac
[[ $2 =~ ^192\.168\.104\.[0-9]+$ && $3 =~ ^192\.168\.104\.[0-9]+$ && $2 != "$3" ]]
ip netns add tailpair
trap 'ip netns del tailpair' ERR
ip link add tailvx type vxlan id 407 local "$2" remote "$3" dstport 4789 nolearning
ip link set tailvx netns tailpair
ip -n tailpair link set lo up
ip -n tailpair addr add "192.0.2.$id/30" dev tailvx
ip -n tailpair link set tailvx mtu 1400 up
ip netns exec tailpair ethtool -K tailvx tso off gro off gso off >/dev/null
ip netns exec tailpair tc qdisc add dev tailvx root netem delay 5ms limit 80 rate 20mbit
