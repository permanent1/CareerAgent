"""Validate the rendered Compose network before starting containers."""

import json
import sys
from ipaddress import ip_address, ip_network


def check_proxy_network(config: dict) -> None:
    network = config["networks"]["web-proxy"]["ipam"]["config"][0]
    subnet = ip_network(network["subnet"])
    if not network.get("ip_range"):
        raise ValueError("web-proxy needs ip_range to reserve the static proxy address")
    dynamic = ip_network(network["ip_range"])
    proxy = ip_address(
        config["services"]["web"]["networks"]["web-proxy"]["ipv4_address"]
    )
    if not dynamic.subnet_of(subnet):
        raise ValueError("web-proxy ip_range must be inside its subnet")
    if proxy not in subnet or proxy in (
        subnet.network_address,
        subnet.broadcast_address,
    ):
        raise ValueError("web proxy must use a host address inside its subnet")
    if proxy in dynamic:
        raise ValueError("web proxy address overlaps automatic API address allocation")


if __name__ == "__main__":
    check_proxy_network(json.load(sys.stdin))
    print("Compose proxy address allocation is valid")
