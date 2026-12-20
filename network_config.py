"""Container network compatibility settings for HTTPS clients."""

import socket

from urllib3.util import connection


def force_ipv4():
    """Restrict DNS resolution and urllib3 socket creation to IPv4."""
    connection.allowed_gai_family = lambda: socket.AF_INET


force_ipv4()
