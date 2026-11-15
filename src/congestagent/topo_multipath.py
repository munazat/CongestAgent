"""
Minimal multi-path topology for CongestAgent, built for an environment where
the kernel has HTB/TBF but NOT netem (confirmed: CONFIG_NET_SCH_NETEM not set).

Two fully independent paths between h1 and h2:
  Path A: h1-eth0 -- s1 -- h2-eth0   (subnet 10.0.1.0/24)
  Path B: h1-eth1 -- s2 -- h2-eth1   (subnet 10.0.2.0/24)

Bandwidth bottleneck on each path via TCLink bw= (HTB -- confirmed working).
Non-congestive loss emulated via iptables statistic module on the receiving
host's interface for that path (since netem's `loss=` is unavailable here).

This lets a "decision agent" meaningfully choose which path carries a given
flow's traffic -- the structural piece that was missing from the original
single-link dumbbell.
"""
import sys
from mininet.net import Mininet
from mininet.node import OVSBridge
from mininet.link import TCLink
from mininet.log import setLogLevel

setLogLevel('warning')


def build_net(bw_a=10, bw_b=10):
    net = Mininet(controller=None, switch=OVSBridge, link=TCLink, build=False)

    h1 = net.addHost('h1')
    h2 = net.addHost('h2')
    s1 = net.addSwitch('s1', datapath='user')
    s2 = net.addSwitch('s2', datapath='user')

    # Path A
    net.addLink(h1, s1, cls=TCLink, bw=bw_a, intfName1='h1-ethA', intfName2='s1-eth1')
    net.addLink(h2, s1, cls=TCLink, bw=bw_a, intfName1='h2-ethA', intfName2='s1-eth2')

    # Path B
    net.addLink(h1, s2, cls=TCLink, bw=bw_b, intfName1='h1-ethB', intfName2='s2-eth1')
    net.addLink(h2, s2, cls=TCLink, bw=bw_b, intfName1='h2-ethB', intfName2='s2-eth2')

    net.build()
    net.start()

    h1.setIP('10.0.1.1/24', intf='h1-ethA')
    h2.setIP('10.0.1.2/24', intf='h2-ethA')
    h1.setIP('10.0.2.1/24', intf='h1-ethB')
    h2.setIP('10.0.2.2/24', intf='h2-ethB')

    # IMPORTANT: this sandbox's veth+OVS-userspace-datapath combination
    # silently corrupts TCP/UDP checksums unless hardware-offload features
    # are disabled on every host-side interface. Confirmed experimentally:
    # without this, iperf3 TCP/UDP never completes a single byte transfer
    # (connects, then hangs), while ICMP (no offload-sensitive checksum
    # path) works fine and misleadingly suggests the network is healthy.
    for host, intf in [(h1, 'h1-ethA'), (h2, 'h2-ethA'),
                        (h1, 'h1-ethB'), (h2, 'h2-ethB')]:
        host.cmd(f'ethtool -K {intf} tx off rx off sg off tso off gso off gro off')

    return net, h1, h2


def apply_degradation_loss(host, intf, pct):
    """Random-drop a percentage of inbound packets on `intf` using iptables
    (stand-in for netem's `loss=` which this kernel does not support)."""
    prob = pct / 100.0
    host.cmd(f'iptables -A INPUT -i {intf} -m statistic --mode random '
             f'--probability {prob} -j DROP')


def clear_degradation_loss(host):
    host.cmd('iptables -F INPUT')


if __name__ == '__main__':
    net, h1, h2 = build_net()
    print("=== Path A connectivity ===", flush=True)
    print(h1.cmd('ping -c 3 -W 2 10.0.1.2'), flush=True)
    print("=== Path B connectivity ===", flush=True)
    print(h1.cmd('ping -c 3 -W 2 10.0.2.2'), flush=True)

    print("=== Applying 20% loss on path B (degradation test) ===", flush=True)
    apply_degradation_loss(h2, 'h2-ethB', 20)
    print(h1.cmd('ping -c 20 -W 2 10.0.2.2'), flush=True)

    net.stop()
    print("DONE", flush=True)
