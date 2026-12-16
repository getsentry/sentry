from __future__ import annotations

import socket
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from functools import partial
from typing import Any, Optional, cast

from requests import Response
from requests import Session as _Session
from requests.adapters import DEFAULT_POOLBLOCK, DEFAULT_RETRIES, HTTPAdapter, Retry
from urllib3.connection import HTTPConnection, HTTPSConnection
from urllib3.connectionpool import HTTPConnectionPool, HTTPSConnectionPool
from urllib3.connectionpool import connection_from_url as _connection_from_url
from urllib3.exceptions import ConnectTimeoutError, NewConnectionError
from urllib3.poolmanager import PoolManager
from urllib3.util.connection import _TYPE_SOCKET_OPTIONS, _set_socket_options
from urllib3.util.timeout import _DEFAULT_TIMEOUT

from sentry import VERSION as SENTRY_VERSION
from sentry.net.socket import safe_create_connection

IsIpAddressPermitted = Optional[Callable[[str], bool]]
_connection_observer: ContextVar[Callable[[socket.socket], None] | None] = ContextVar(
    "safe_connection_observer", default=None
)


@contextmanager
def observe_safe_connections(observer: Callable[[socket.socket], None]) -> Iterator[None]:
    """Expose connected sockets before urllib3 wraps them in TLS."""
    token = _connection_observer.set(observer)
    try:
        yield
    finally:
        _connection_observer.reset(token)


class SafeConnectionMixin:
    """
    HACK(mattrobenolt): Most of this is yanked out of core urllib3
    to override `_new_conn` with the ability to create our own socket.
    """

    is_ipaddress_permitted: IsIpAddressPermitted = None
    source_address: tuple[str, int] | None
    socket_options: _TYPE_SOCKET_OPTIONS | None
    timeout: float | None
    port: int

    def __init__(
        self,
        *args: Any,
        is_ipaddress_permitted: IsIpAddressPermitted = None,
        **kwargs: Any,
    ) -> None:
        self.is_ipaddress_permitted = is_ipaddress_permitted
        super().__init__(*args, **kwargs)

    # urllib3.connection.HTTPConnection.host
    # These `host` properties need rebound otherwise `self._dns_host` doesn't
    # get set correctly.
    @property
    def host(self) -> str:
        """
        Getter method to remove any trailing dots that indicate the hostname is an FQDN.
        In general, SSL certificates don't include the trailing dot indicating a
        fully-qualified domain name, and thus, they don't validate properly when
        checked against a domain name that includes the dot. In addition, some
        servers may not expect to receive the trailing dot when provided.
        However, the hostname with trailing dot is critical to DNS resolution; doing a
        lookup with the trailing dot will properly only resolve the appropriate FQDN,
        whereas a lookup without a trailing dot will search the system's search domain
        list. Thus, it's important to keep the original host around for use only in
        those cases where it's appropriate (i.e., when doing DNS lookup to establish the
        actual TCP connection across which we're going to send HTTP requests).
        """
        return self._dns_host.rstrip(".")

    @host.setter
    def host(self, value: str) -> None:
        """
        Setter for the `host` property.
        We assume that only urllib3 uses the _dns_host attribute; httplib itself
        only uses `host`, and it seems reasonable that other libraries follow suit.
        """
        self._dns_host = value

    # urllib3.connection.HTTPConnection._new_conn
    def _new_conn(self) -> socket.socket:
        """Establish a socket connection and set nodelay settings on it.
        :return: New socket connection.
        """
        extra_kw: dict[str, Any] = {}
        if self.source_address:
            extra_kw["source_address"] = self.source_address

        if self.socket_options:
            extra_kw["socket_options"] = self.socket_options

        try:
            # Begin custom code.
            conn = safe_create_connection(
                (self._dns_host, self.port),
                self.timeout,
                is_ipaddress_permitted=self.is_ipaddress_permitted,
                **extra_kw,
            )
            # End custom code.

        except TimeoutError:
            raise ConnectTimeoutError(
                self,
                f"Connection to {self.host} timed out. (connect timeout={self.timeout})",
            )

        except OSError as e:
            raise NewConnectionError(
                cast(HTTPConnection, self), f"Failed to establish a new connection: {e}"
            )

        observer = _connection_observer.get()
        if observer is not None:
            try:
                observer(conn)
            except OSError:
                conn.close()
                raise
        return conn


class SafeHTTPConnection(SafeConnectionMixin, HTTPConnection):
    pass


class SafeHTTPSConnection(SafeConnectionMixin, HTTPSConnection):
    pass


class SafeHTTPConnectionPool(HTTPConnectionPool):
    ConnectionCls = SafeHTTPConnection

    def __init__(
        self,
        *args: Any,
        is_ipaddress_permitted: IsIpAddressPermitted = None,
        **kwargs: Any,
    ) -> None:
        super().__init__(*args, **kwargs)
        self.ConnectionCls = cast(
            type[SafeHTTPConnection],
            partial(self.ConnectionCls, is_ipaddress_permitted=is_ipaddress_permitted),
        )


class SafeHTTPSConnectionPool(HTTPSConnectionPool):
    ConnectionCls = SafeHTTPSConnection

    def __init__(
        self,
        *args: Any,
        is_ipaddress_permitted: IsIpAddressPermitted = None,
        **kwargs: Any,
    ) -> None:
        super().__init__(*args, **kwargs)
        self.ConnectionCls = cast(
            type[SafeHTTPSConnection],
            partial(self.ConnectionCls, is_ipaddress_permitted=is_ipaddress_permitted),
        )


class SafePoolManager(PoolManager):
    """
    This custom PoolManager is needed to override
    pool_classes_by_scheme which allows us to set which
    ConnectionPool classes to create.
    """

    def __init__(
        self,
        *args: Any,
        is_ipaddress_permitted: IsIpAddressPermitted = None,
        **kwargs: Any,
    ) -> None:
        PoolManager.__init__(self, *args, **kwargs)
        self.pool_classes_by_scheme = {
            "http": partial(SafeHTTPConnectionPool, is_ipaddress_permitted=is_ipaddress_permitted),  # type: ignore[dict-item]  # https://github.com/urllib3/urllib3/issues/3554
            "https": partial(  # type: ignore[dict-item]  # https://github.com/urllib3/urllib3/issues/3554
                SafeHTTPSConnectionPool, is_ipaddress_permitted=is_ipaddress_permitted
            ),
        }


class BlacklistAdapter(HTTPAdapter):
    """
    We need a custom HTTPAdapter to initialize our custom SafePoolManager
    rather than the default PoolManager.
    """

    is_ipaddress_permitted: IsIpAddressPermitted = None

    def __init__(
        self,
        is_ipaddress_permitted: IsIpAddressPermitted = None,
        max_retries: Retry | None | int = DEFAULT_RETRIES,
    ) -> None:
        # If is_ipaddress_permitted is defined, then we pass it as an additional parameter to freshly created
        # `urllib3.connectionpool.ConnectionPool` instances managed by `SafePoolManager`.
        self.is_ipaddress_permitted = is_ipaddress_permitted
        super().__init__(max_retries=max_retries)

    def init_poolmanager(
        self, connections: int, maxsize: int, block: bool = DEFAULT_POOLBLOCK, **pool_kwargs: Any
    ) -> None:
        self._pool_connections = connections
        self._pool_maxsize = maxsize
        self._pool_block = block
        # Begin custom code.
        self.poolmanager = SafePoolManager(
            num_pools=connections,
            maxsize=maxsize,
            block=block,
            is_ipaddress_permitted=self.is_ipaddress_permitted,
            **pool_kwargs,
        )
        # End custom code.


class TimeoutAdapter(HTTPAdapter):
    def __init__(
        self,
        pool_connections: int = 10,
        pool_maxsize: int = 10,
        max_retries: Retry | int = 0,
        pool_block: bool = False,
        timeout: float | None = None,
    ) -> None:
        HTTPAdapter.__init__(
            self,
            pool_connections=pool_connections,
            pool_maxsize=pool_maxsize,
            max_retries=max_retries,
            pool_block=pool_block,
        )
        if timeout is None:
            timeout = 10.0
        self.default_timeout: float = timeout

    def send(self, *args: Any, **kwargs: Any) -> Response:
        if kwargs.get("timeout") is None:
            kwargs["timeout"] = self.default_timeout
        return HTTPAdapter.send(self, *args, **kwargs)


USER_AGENT = f"sentry/{SENTRY_VERSION} (https://sentry.io)"


class Session(_Session):
    def request(self, *args: Any, **kwargs: Any) -> Response:
        kwargs.setdefault("timeout", 30)
        response = _Session.request(self, *args, **kwargs)
        # requests' attempts to use chardet internally when no encoding is found
        # and we want to avoid that slow behavior
        if not response.encoding:
            response.encoding = "utf-8"
        return response


class SafeSession(Session):
    def __init__(
        self,
        is_ipaddress_permitted: IsIpAddressPermitted = None,
        max_retries: Retry | int | None = None,
    ) -> None:
        Session.__init__(self)
        self.headers.update({"User-Agent": USER_AGENT})
        adapter = BlacklistAdapter(
            is_ipaddress_permitted=is_ipaddress_permitted, max_retries=max_retries
        )
        self.mount("https://", adapter)
        self.mount("http://", adapter)


class UnixHTTPConnection(HTTPConnection):
    default_socket_options = []

    def __init__(self, host: str, **kwargs: Any) -> None:
        # We're using the `host` as the socket path, but
        # urllib3 uses this host as the Host header by default.
        # If we send along the socket path as a Host header, this is
        # never what you want and would typically be malformed value.
        # So we fake this by sending along `localhost` by default as
        # other libraries do.
        self.socket_path = host
        super().__init__(host="localhost", **kwargs)

    def _new_conn(self) -> socket.socket:
        sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)

        # If provided, set socket level options before connecting.
        _set_socket_options(sock, self.socket_options)

        if cast("object", self.timeout) is not _DEFAULT_TIMEOUT:
            sock.settimeout(self.timeout)
        sock.connect(self.socket_path)
        return sock


class UnixHTTPConnectionPool(HTTPConnectionPool):
    ConnectionCls = UnixHTTPConnection

    def __str__(self) -> str:
        return f"{type(self).__name__}(host={self.host!r})"


def connection_from_url(endpoint: str, **kw: Any) -> HTTPConnectionPool:
    if endpoint[:1] == "/":
        return UnixHTTPConnectionPool(endpoint, **kw)
    return _connection_from_url(endpoint, **kw)
