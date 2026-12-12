"""Asynchronous Python client for IPP."""

from __future__ import annotations

from asyncio import timeout
from dataclasses import dataclass
from importlib import metadata
from socket import gaierror
from ssl import SSLCertVerificationError, SSLContext, SSLError
from struct import error as structerror
from typing import TYPE_CHECKING, Any

import aiohttp
from deepmerge import always_merger
from yarl import URL

from .const import (
    DEFAULT_CHARSET,
    DEFAULT_CHARSET_LANGUAGE,
    DEFAULT_PRINTER_ATTRIBUTES,
    DEFAULT_PROTO_VERSION,
)
from .enums import IppOperation, IppStatus
from .exceptions import (
    IPPConnectionError,
    IPPConnectionTLSError,
    IPPConnectionUpgradeRequired,
    IPPError,
    IPPParseError,
    IPPResponseError,
    IPPVersionNotSupportedError,
)
from .models import Printer
from .parser import parse as parse_response
from .scrub import encode_capture, scrub
from .serializer import encode_dict

if TYPE_CHECKING:
    from collections.abc import Mapping

# The distribution is published as aioipp; the import name stays pyipp
VERSION = metadata.version("aioipp")


@dataclass
class IPP:
    """Main class for handling connections with IPP servers."""

    host: str
    base_path: str = "/ipp/print"
    password: str | None = None
    port: int = 631
    request_timeout: int = 8
    session: aiohttp.client.ClientSession | None = None
    tls: bool = False
    username: str | None = None
    verify_ssl: bool = False
    user_agent: str | None = None
    ipp_version: tuple[int, int] = DEFAULT_PROTO_VERSION
    # Used for TLS instead of a context built from verify_ssl, e.g. to offer
    # cipher suites an older printer needs. verify_ssl is ignored when set.
    ssl_context: SSLContext | None = None

    _close_session: bool = False
    _printer_uri: str = ""
    _printer: Printer | None = None

    def __post_init__(self) -> None:
        """Initialize connection parameters."""
        if self.host.startswith(("ipp://", "ipps://")):
            self._printer_uri = self.host
            printer_uri = URL(self.host)

            if printer_uri.host is not None:
                self.host = printer_uri.host

            if printer_uri.port is not None:
                self.port = printer_uri.port

            self.tls = printer_uri.scheme == "ipps"  # pylint: disable=W0143
            self.base_path = printer_uri.path
        else:
            self._printer_uri = self._build_printer_uri()

        if self.user_agent is None:
            self.user_agent = f"PythonIPP/{VERSION}"

    async def _request(
        self,
        uri: str = "",
        data: Any | None = None,
        params: Mapping[str, str] | None = None,
    ) -> bytes:
        """Handle a request to an IPP server."""
        scheme = "https" if self.tls else "http"

        method = "POST"
        url = URL.build(
            scheme=scheme,
            host=self.host,
            port=self.port,
            path=self.base_path,
        ).join(URL(uri))

        auth = None
        if self.username and self.password:
            auth = aiohttp.BasicAuth(self.username, self.password)

        headers: dict[str, str] = {
            "User-Agent": self.user_agent or f"PythonIPP/{VERSION}",
            "Content-Type": "application/ipp",
            "Accept": "application/ipp, text/plain, */*",
            # Some printers (e.g. Xerox WorkCentre 6515) answer 406 to any
            # request that offers compression, which aiohttp does by default.
            "Accept-Encoding": "identity",
        }

        if self.session is None:
            self.session = aiohttp.ClientSession()
            self._close_session = True

        if isinstance(data, dict):
            data = encode_dict(data)

        try:
            async with timeout(self.request_timeout):
                response = await self.session.request(
                    method,
                    url,
                    auth=auth,
                    data=data,
                    params=params,
                    headers=headers,
                    ssl=(
                        self.verify_ssl
                        if self.ssl_context is None
                        else self.ssl_context
                    ),
                )
        except TimeoutError as exc:
            raise IPPConnectionError(
                "Timeout occurred while connecting to IPP server.",
            ) from exc
        except aiohttp.ClientSSLError as exc:
            reason = _tls_error_reason(exc)
            raise IPPConnectionTLSError(
                f"TLS handshake with IPP server failed: {reason}",  # noqa: EM102
                reason=reason,
            ) from exc
        except (aiohttp.ClientError, gaierror) as exc:
            raise IPPConnectionError(
                "Error occurred while communicating with IPP server.",
            ) from exc

        # The protocol list may span several Upgrade field lines.
        upgrade = ", ".join(response.headers.getall("Upgrade", []))
        # Some printers (e.g. Fuji Xerox DocuPrint) answer plain IPP with
        # 406 Not Acceptable plus an Upgrade: TLS header instead of 426.
        # Over TLS such a header cannot be asking for TLS, so ignore it there.
        if response.status == 426 or (
            not self.tls and response.status // 100 == 4 and "TLS" in upgrade.upper()
        ):
            response.close()
            raise IPPConnectionUpgradeRequired(
                "Connection upgrade required while communicating with IPP server.",
                {"upgrade": upgrade or None},
            )

        if (response.status // 100) in [4, 5]:
            content = await response.read()
            response.close()

            raise IPPResponseError(
                f"HTTP {response.status}",  # noqa: EM102
                {
                    "content-type": response.headers.get("Content-Type"),
                    "message": content.decode("utf8"),
                    "status-code": response.status,
                },
            )

        return await response.read()

    def _build_printer_uri(self) -> str:
        scheme = "ipps" if self.tls else "ipp"

        return URL.build(
            scheme=scheme,
            host=self.host,
            port=self.port,
            path=self.base_path,
        ).human_repr()

    def _message(self, operation: IppOperation, msg: dict[str, Any]) -> dict[str, Any]:
        """Build a request message to be sent to the server."""
        base = {
            "version": self.ipp_version,
            "operation": operation,
            "request-id": None,  # will get added by serializer if one isn't given
            "operation-attributes-tag": {  # these are required to be in this order
                "attributes-charset": DEFAULT_CHARSET,
                "attributes-natural-language": DEFAULT_CHARSET_LANGUAGE,
                "printer-uri": self._printer_uri,
                "requesting-user-name": "PythonIPP",
            },
        }

        return always_merger.merge(base, msg)

    async def execute(
        self,
        operation: IppOperation,
        message: dict[str, Any],
    ) -> dict[str, Any]:
        """Send a request message to the server."""
        parsed, _ = await self._execute(operation, message)
        return parsed

    async def _execute(
        self,
        operation: IppOperation,
        message: dict[str, Any],
    ) -> tuple[dict[str, Any], bytes]:
        """Send a request message and return the parsed and raw response."""
        message = self._message(operation, message)
        response = await self._request(data=message)

        try:
            parsed = parse_response(response)
        except (structerror, Exception) as exc:  # disable=broad-except
            raise _parse_error(exc, response) from exc

        if parsed["status-code"] == IppStatus.ERROR_VERSION_NOT_SUPPORTED:
            raise IPPVersionNotSupportedError("IPP version not supported by server")

        if parsed["status-code"] not in range(0x200):
            raise IPPError(
                "Unexpected printer status code",
                {"status-code": parsed["status-code"]},
            )

        return parsed, response

    async def raw(self, operation: IppOperation, message: dict[str, Any]) -> bytes:
        """Send a request message to the server and return raw response."""
        message = self._message(operation, message)

        return await self._request(data=message)

    async def close(self) -> None:
        """Close open client session."""
        if self.session and self._close_session:
            await self.session.close()

    async def printer(self) -> Printer:
        """Get printer information from server."""
        response_data, response = await self._execute(
            IppOperation.GET_PRINTER_ATTRIBUTES,
            {
                "operation-attributes-tag": {
                    "requested-attributes": DEFAULT_PRINTER_ATTRIBUTES,
                },
            },
        )

        parsed: dict[str, Any] = next(iter(response_data["printers"] or []), {})

        try:
            if self._printer is None:
                self._printer = Printer.from_dict(parsed)
            else:
                self._printer.update_from_dict(parsed)
        except Exception as exc:
            raise _parse_error(exc, response) from exc

        return self._printer

    async def __aenter__(self) -> IPP:  # noqa: PYI034
        """Async enter."""
        return self

    async def __aexit__(self, *_exec_info: object) -> None:
        """Async exit."""
        await self.close()


def _parse_error(exc: Exception, response: bytes) -> IPPParseError:
    """Return a parse error that carries the scrubbed printer response.

    The message is the short cause, suitable for showing to a user. The
    scrubbed response is attached as a note, so it appears in a logged
    traceback without making the message itself long.
    """
    scrubbed = scrub(response)
    error = IPPParseError(f"{type(exc).__name__}: {exc}", scrubbed_response=scrubbed)
    error.add_note(
        f"aioipp {VERSION} could not parse this printer's response. To report"
        " it, include the block below in an issue at"
        " https://github.com/brianegge/aioipp/issues. Serial numbers, UUIDs,"
        " hosts and names have been masked.\n" + encode_capture(scrubbed),
    )
    return error


def _tls_error_reason(exc: aiohttp.ClientSSLError) -> str:
    """Return a short description of why a TLS handshake failed."""
    if isinstance(exc, aiohttp.ClientConnectorCertificateError):
        err: Exception = exc.certificate_error
    else:
        err = exc.os_error

    if isinstance(err, SSLCertVerificationError) and err.verify_message:
        return f"{err.reason or 'CERTIFICATE_VERIFY_FAILED'}: {err.verify_message}"
    if isinstance(err, SSLError) and err.reason:
        return str(err.reason)
    return str(err) or type(err).__name__
