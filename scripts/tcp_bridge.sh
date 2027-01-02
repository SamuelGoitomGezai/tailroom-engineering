#!/usr/bin/env bash
# Repeat the experiment with the network queue downstream of the TCP endpoint.
set -euo pipefail
case "${1:-}" in
    client) id=1 ;;
    server) id=2 ;;
    *) exit 2 ;;
esac
ip netns add tailwire
ip -n tailpair addr del "192.0.2.$id/30" dev tailvx
ip -n tailpair link set tailvx netns tailwire
ip link add edge0 netns tailpair type veth peer name wire0 netns tailwire
ip -n tailwire link add br0 type bridge stp_state 0 forward_delay 0
for nic in tailvx wire0; do
    ip -n tailwire link set "$nic" mtu 1400 master br0 up
    ip netns exec tailwire ethtool -K "$nic" tso off gro off gso off >/dev/null
done
ip -n tailwire link set br0 up
ip -n tailpair link set edge0 mtu 1400 up
ip netns exec tailpair ethtool -K edge0 tso off gro off gso off >/dev/null
ip -n tailpair addr add "192.0.2.$id/30" dev edge0
