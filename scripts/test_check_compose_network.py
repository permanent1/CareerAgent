"""Regression tests for Compose static/dynamic address collisions."""

import unittest

from check_compose_network import check_proxy_network


class ProxyNetworkTests(unittest.TestCase):
    def setUp(self):
        self.network = {"subnet": "172.30.224.0/28", "ip_range": "172.30.224.8/29"}
        self.proxy = {"ipv4_address": "172.30.224.2"}
        self.config = {
            "networks": {"web-proxy": {"ipam": {"config": [self.network]}}},
            "services": {"web": {"networks": {"web-proxy": self.proxy}}},
        }

    def test_separate_static_and_dynamic_addresses(self):
        check_proxy_network(self.config)

    def test_original_unrestricted_pool_is_rejected(self):
        del self.network["ip_range"]
        with self.assertRaisesRegex(ValueError, "needs ip_range"):
            check_proxy_network(self.config)

    def test_overlapping_static_address_is_rejected(self):
        self.network["ip_range"] = "172.30.224.0/28"
        with self.assertRaisesRegex(ValueError, "overlaps"):
            check_proxy_network(self.config)

    def test_dynamic_range_outside_subnet_is_rejected(self):
        self.network["ip_range"] = "172.30.225.8/29"
        with self.assertRaisesRegex(ValueError, "ip_range must be inside"):
            check_proxy_network(self.config)

    def test_static_address_outside_subnet_is_rejected(self):
        self.proxy["ipv4_address"] = "172.30.225.2"
        with self.assertRaisesRegex(ValueError, "host address inside"):
            check_proxy_network(self.config)


if __name__ == "__main__":
    unittest.main()
