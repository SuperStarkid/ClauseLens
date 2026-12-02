"""Assert that the network block installed by the test package is active."""

from __future__ import annotations

import socket
import unittest

from tests import NetworkBlocked


class OfflineGuardTests(unittest.TestCase):
    def test_socket_construction_is_blocked(self):
        with self.assertRaises(NetworkBlocked):
            socket.socket()

    def test_create_connection_is_blocked(self):
        with self.assertRaises(NetworkBlocked):
            socket.create_connection(("127.0.0.1", 1))


if __name__ == "__main__":
    unittest.main()
