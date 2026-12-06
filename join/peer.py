"""Minimal HTTP client for the station-to-station join handoff.

The public API is the source station's ``POST /join``; the source then hands
the resolved pair to the other station's internal ``POST /join/handoff`` over
the loopback HTTP link configured by ``CUE_PEER_URL``.
"""
from dataclasses import dataclass
import json
from http.client import HTTPConnection, HTTPException
from urllib.parse import urlsplit


HANDOFF_PATH = '/join/handoff'
REQUEST_TIMEOUT_SECONDS = 10.0


class PeerUnreachable(Exception):
    """The peer could not be reached or returned no interpretable answer."""


@dataclass(frozen=True)
class PeerReply:
    status: int
    body: dict


def post_handoff(peer_url: str | None, payload: dict,
                 *, timeout: float = REQUEST_TIMEOUT_SECONDS) -> PeerReply:
    if not peer_url:
        raise PeerUnreachable('CUE_PEER_URL is not configured for this station')
    parts = urlsplit(peer_url)
    if parts.scheme != 'http' or not parts.hostname:
        raise PeerUnreachable(f'CUE_PEER_URL must be an http loopback URL, got {peer_url!r}')
    path = parts.path.rstrip('/') + HANDOFF_PATH
    body = json.dumps(payload, ensure_ascii=False).encode('utf-8')
    connection = HTTPConnection(parts.hostname, parts.port, timeout=timeout)
    try:
        try:
            connection.request(
                'POST', path, body=body,
                headers={'Content-Type': 'application/json; charset=utf-8'})
            response = connection.getresponse()
            raw = response.read()
            status = response.status
        except (OSError, HTTPException) as error:
            raise PeerUnreachable(str(error)) from error
    finally:
        connection.close()
    try:
        parsed = json.loads(raw.decode('utf-8')) if raw else None
    except (ValueError, UnicodeDecodeError):
        parsed = None
    return PeerReply(status, parsed if isinstance(parsed, dict) else {})
