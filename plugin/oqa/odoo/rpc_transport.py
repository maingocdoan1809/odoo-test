"""Persistent direct HTTP connections for an Odoo RPC opener."""

import http.client
import io
import socket
from threading import Lock
from urllib.request import HTTPHandler, HTTPSHandler
from urllib.response import addinfourl


_loopback = {}
_loopback_lock = Lock()
_stale = (http.client.RemoteDisconnected, http.client.BadStatusLine, ConnectionResetError)


def _connect(address, timeout, source_address=None):
    host, port = address
    if host.lower() != "localhost":
        return socket.create_connection(address, timeout, source_address)
    key = (host.lower(), port)
    with _loopback_lock:
        first = _loopback.get(key, "127.0.0.1")
    try:
        connection = socket.create_connection((first, port), timeout, source_address)
        with _loopback_lock:
            _loopback.setdefault(key, first)
        return connection
    except OSError:
        # Only localhost is eligible. Keep the original HTTP Host and TLS server name.
        fallback = "::1" if first == "127.0.0.1" else "127.0.0.1"
        connection = socket.create_connection((fallback, port), timeout, source_address)
        with _loopback_lock:
            _loopback[key] = fallback
        return connection


class _Persistent:
    def __init__(self, lock):
        super().__init__()
        self._lock = lock
        self._connection = None

    def _close(self):
        if self._connection is not None:
            self._connection[1].close()
            self._connection = None

    def _open(self, request):
        host = request.host
        headers = dict(request.header_items())
        method, target, data = request.get_method(), request.selector, request.data
        repeatable = method in {"GET", "HEAD"} or getattr(request, "oqa_read_only", False)
        with self._lock:
            if self._connection and self._connection[0] != host:
                self._close()
            for attempt in range(2):
                reused = self._connection is not None and self._connection[1].sock is not None
                if self._connection is None:
                    conn = self._new(host, request.timeout)
                    conn._create_connection = _connect
                    self._connection = (host, conn)
                _, conn = self._connection
                conn.timeout = request.timeout
                if conn.sock is not None:
                    conn.sock.settimeout(request.timeout)
                try:
                    conn.request(method, target, data, headers)
                    with conn.getresponse() as raw:
                        response = addinfourl(io.BytesIO(raw.read()), raw.headers, request.full_url, raw.status)
                        response.msg = raw.reason
                    return response
                except _stale:
                    self._close()
                    if attempt or not reused or not repeatable:
                        raise
                except (OSError, http.client.HTTPException):
                    self._close()
                    raise


class PersistentHTTP(_Persistent, HTTPHandler):
    def _new(self, host, timeout):
        return http.client.HTTPConnection(host, timeout=timeout)

    def http_open(self, request):
        return super().http_open(request) if request.has_proxy() else self._open(request)


class PersistentHTTPS(_Persistent, HTTPSHandler):
    def _new(self, host, timeout):
        return http.client.HTTPSConnection(host, timeout=timeout, context=self._context)

    def https_open(self, request):
        if request.has_proxy() or getattr(request, "_tunnel_host", None):
            return super().https_open(request)
        return self._open(request)
