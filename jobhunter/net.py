"""Is the internet reachable? The agent stops, without using up any work, while it is not."""

import ipaddress
import socket
import ssl
import time
import urllib.error
import urllib.request
import zlib
from urllib.parse import urlsplit

HOSTS = ("www.google.com", "github.com")
_last = [0.0, False]  # when checked, result


def online(fresh=False):
    """A verified TLS handshake, so a hotspot or "out of data" login page counts as offline."""
    if not fresh and time.monotonic() - _last[0] < 10:
        return _last[1]
    up = False
    for host in HOSTS:
        try:
            with (
                socket.create_connection((host, 443), timeout=8) as raw,
                ssl.create_default_context().wrap_socket(raw, server_hostname=host),
            ):
                up = True
                break
        except OSError:
            pass
    _last[:] = time.monotonic(), up
    return up


# ---------- reading pages that strangers wrote ----------

LARGEST = 60_000_000  # bytes, after unpacking


def public(url):
    """Is this a web address on the internet, not a file, this computer or the home network?"""
    parts = urlsplit(str(url))
    if parts.scheme not in ("http", "https") or not parts.hostname:
        return False
    try:
        found = {row[4][0] for row in socket.getaddrinfo(parts.hostname, parts.port or 443, type=socket.SOCK_STREAM)}
    except (OSError, UnicodeError, ValueError):
        raise urllib.error.URLError(f"Could not find {parts.hostname}") from None
    return bool(found) and all(ipaddress.ip_address(a.split("%")[0]).is_global for a in found)


class _Careful(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not public(newurl):
            raise urllib.error.URLError("Redirected away from the public web")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


_opener = urllib.request.build_opener(_Careful)


def open_public(request, timeout=30):
    """urlopen for addresses that came from a website or a list. Every redirect is checked too."""
    if not public(request.full_url):
        raise urllib.error.URLError("Not a public web address")
    return _opener.open(request, timeout=timeout)


def unpack(body):
    """Unzip, but never more than LARGEST bytes: a small file can hide a huge one."""
    if body[:2] != b"\x1f\x8b":
        return body
    text = zlib.decompressobj(31).decompress(body, LARGEST)
    if len(text) >= LARGEST:
        raise ValueError("The page is too large")
    return text
