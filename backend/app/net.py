"""Prefer IPv4 for every outgoing connection in this process.

Some home and ISP networks advertise IPv6 but drop it. Python then tries the IPv6 address
first and every new connection to Google (Firebase Auth, Firestore token refresh, Gemini)
hangs for minutes before falling back. Putting IPv4 addresses first fixes all of them.
Turned on by FORCE_IPV4=1 (the default); set FORCE_IPV4=0 to leave DNS order alone.
"""

from __future__ import annotations

import socket

_original = socket.getaddrinfo
_patched = False


def prefer_ipv4() -> None:
    global _patched
    if _patched:
        return

    def getaddrinfo(host, port, family=0, type=0, proto=0, flags=0):
        results = _original(host, port, family, type, proto, flags)
        if family == 0:
            v4 = [r for r in results if r[0] == socket.AF_INET]
            if v4:
                return v4
        return results

    socket.getaddrinfo = getaddrinfo
    _patched = True
