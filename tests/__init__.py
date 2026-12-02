"""Offline test package: the suite runs with no network.

`socket.socket` is replaced by a subclass whose constructor raises, so any
attempt to open a socket fails loudly. A subclass is used instead of a plain
function because some libraries import `socket.socket` and subclass it; those
imports keep working, and only construction fails. `tests/test_offline.py`
asserts that the guard is active.
"""

from __future__ import annotations

import socket


class NetworkBlocked(RuntimeError):
    """Raised when a test tries to open a network connection."""


class _BlockedSocket(socket.socket):
    def __init__(self, *args, **kwargs):
        raise NetworkBlocked("network access is disabled in the offline test suite")


def _blocked_connection(*args, **kwargs):
    raise NetworkBlocked("network access is disabled in the offline test suite")


socket.socket = _BlockedSocket  # type: ignore[misc]
socket.create_connection = _blocked_connection  # type: ignore[assignment]
