import unittest
from unittest.mock import patch

from garden_pilot.child_session import proxy


class ChildSessionProxyTests(unittest.TestCase):
    def test_parses_windows_proxy_map_and_filters_remote_endpoints(self):
        self.assertEqual(
            proxy.loopback_endpoints(
                "http=127.0.0.1:8080;https=127.0.0.1:8080;"
                "socks=[::1]:1080;bad=localhost:nope;http=proxy.example.invalid:80"
            ),
            (("127.0.0.1", 8080), ("::1", 1080)),
        )

    def test_reports_unreachable_proxy_without_logging_its_address(self):
        with (patch.object(proxy.winreg, "OpenKey"),
              patch.object(proxy.winreg, "QueryValueEx", side_effect=[(1, 0), ("localhost:8080", 0)]),
              patch.object(proxy.socket, "create_connection", side_effect=TimeoutError) as connect):
            warning = proxy.loopback_proxy_warning()
        connect.assert_called_once_with(("localhost", 8080), timeout=0.35)
        self.assertIn("游戏登录", warning)
        self.assertNotIn("8080", warning)

    def test_disabled_proxy_does_not_connect(self):
        with (patch.object(proxy.winreg, "OpenKey"),
              patch.object(proxy.winreg, "QueryValueEx", return_value=(0, 0)),
              patch.object(proxy.socket, "create_connection") as connect):
            self.assertEqual(proxy.loopback_proxy_warning(), "")
        connect.assert_not_called()
