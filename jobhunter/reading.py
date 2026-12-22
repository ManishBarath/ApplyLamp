"""How company boards are downloaded. Used by boards.py and portals.py."""

import json
import re
import threading
import time
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from urllib.parse import urlsplit

from jobhunter import jobs, net

AGENT = "job-finder/0.1"
# Seconds before each request to services that limit us, or that we have no published limit for.
PAUSE = {
    "workday": 4.0,
    "workable": 1.5,
    "personio": 1.5,
    "teamtailor": 0.5,
    "rippling": 0.5,
    "breezy": 0.5,
    "pinpoint": 0.5,
    "bamboohr": 1.0,
    "homerun": 0.5,
    "clearcompany": 1.0,
    "pageup": 1.0,
    "oraclecloud": 1.0,
}
_reading = threading.local()  # the version of the list being read, per thread


class Busy(Exception):
    """The service asked us to slow down, or refused. Stop reading it for this run."""


class Unchanged(Exception):
    """The service says the list is the one that was read last time."""


def fetch(url, data=None, accept="application/json", timeout=30, etag=""):
    req = urllib.request.Request(
        url,
        data=json.dumps(data).encode() if data is not None else None,
        headers={
            "User-Agent": AGENT,
            "Accept": accept,
            "Accept-Encoding": "gzip",
            **({"Content-Type": "application/json"} if data is not None else {}),
            **({"If-None-Match": etag} if etag else {}),
        },
    )
    try:
        with net.open_public(req, timeout) as r:
            body = r.read(40_000_000)
            _reading.tag = getattr(r, "headers", {}).get("ETag") or ""
    except urllib.error.HTTPError as e:
        if e.code == 304:
            raise Unchanged from None
        if e.code in (403, 429, 503):
            raise Busy(f"{e.code} from {urlsplit(url).netloc}") from None
        raise
    return net.unpack(body)


def wait(url):
    host = urlsplit(url).netloc
    time.sleep(next((s for name, s in PAUSE.items() if name in host), 0))


def get(url, data=None):
    wait(url)
    return json.loads(fetch(url, data))


def xml(body):
    """Parse XML from outside. A document type, where entities are declared, is refused."""
    bare = re.sub(rb"<!\[CDATA\[.*?\]\]>|<!--.*?-->", b"", body, flags=re.S)
    if b"\0" in body or b"<!DOCTYPE" in bare or b"<!ENTITY" in bare:
        raise ValueError("XML with a document type is not read")
    return ET.fromstring(body)


def listing(url, parse=json.loads):
    """A board's list of jobs. Raises Unchanged when nothing was added, removed or edited since the last read."""
    wait(url)
    body = fetch(url, etag=getattr(_reading, "etag", ""))
    _reading.etag, _reading.new = "", getattr(_reading, "tag", "")  # later requests in this read are not the list
    return parse(body)


def utc(value):
    """When a job was posted, as UTC to the second, or "" if the service gives only a day or nothing."""
    try:
        if isinstance(value, (int, float)):
            moment = datetime.fromtimestamp(value / 1000, UTC)
        else:
            text = str(value or "").replace(" UTC", "+00:00").replace("Z", "+00:00")
            if len(text) <= 10:
                return ""
            try:
                moment = datetime.fromisoformat(text)
            except ValueError:  # the form used in RSS feeds
                moment = parsedate_to_datetime(str(value))
        return moment.astimezone(UTC).strftime("%Y-%m-%d %H:%M:%S")
    except (ValueError, OverflowError, OSError):
        return ""


def item(title, url, location="", kind="", text="", pay="", remote=False, detail=None, posted=None):
    """detail is an optional function that returns {text, location, remote, kind} when called."""
    found = jobs.job("", title or "", url, location, kind, text, pay)
    return {**found, "remote": bool(remote), "detail": detail, "posted": utc(posted)}
