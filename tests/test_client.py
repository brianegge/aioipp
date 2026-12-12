"""Tests for IPP Client."""

import asyncio

import pytest
from aiohttp import ClientSession
from aiointercept import CallbackResult, aiointercept
from multidict import CIMultiDict

from pyipp import IPP
from pyipp.const import DEFAULT_PRINTER_ATTRIBUTES
from pyipp.enums import IppOperation
from pyipp.exceptions import (
    IPPConnectionError,
    IPPConnectionUpgradeRequired,
    IPPError,
    IPPParseError,
    IPPResponseError,
    IPPVersionNotSupportedError,
)

from . import (
    DEFAULT_PRINTER_HOST,
    DEFAULT_PRINTER_PATH,
    DEFAULT_PRINTER_PORT,
    DEFAULT_PRINTER_URI,
    load_fixture_binary,
)

MATCH_DEFAULT_HOST = f"{DEFAULT_PRINTER_HOST}:{DEFAULT_PRINTER_PORT}"
NON_STANDARD_PORT = 3333


@pytest.mark.asyncio
async def test_ipp_request(mock_aiointercept: aiointercept) -> None:
    """Test IPP response is handled correctly."""
    mock_aiointercept.post(
        f"http://{MATCH_DEFAULT_HOST}{DEFAULT_PRINTER_PATH}",
        status=200,
        headers={"Content-Type": "application/ipp"},
        body=load_fixture_binary("get-printer-attributes-epsonxp6000.bin"),
    )

    async with ClientSession() as session:
        ipp = IPP(DEFAULT_PRINTER_URI, session=session)
        response = await ipp.execute(
            IppOperation.GET_PRINTER_ATTRIBUTES,
            {
                "operation-attributes-tag": {
                    "requested-attributes": DEFAULT_PRINTER_ATTRIBUTES,
                },
            },
        )
        assert response["status-code"] == 0


@pytest.mark.asyncio
async def test_request_does_not_offer_compression(
    mock_aiointercept: aiointercept,
) -> None:
    """Test requests ask for an uncompressed response.

    Some printers answer 406 Not Acceptable to a request that offers
    compression, which aiohttp otherwise does by default.
    """
    mock_aiointercept.post(
        f"https://{MATCH_DEFAULT_HOST}{DEFAULT_PRINTER_PATH}",
        status=200,
        headers={"Content-Type": "application/ipp"},
        body=load_fixture_binary("get-printer-attributes-epsonxp6000.bin"),
    )

    async with ClientSession() as session:
        ipp = IPP(
            host=DEFAULT_PRINTER_HOST,
            port=DEFAULT_PRINTER_PORT,
            tls=True,
            base_path=DEFAULT_PRINTER_PATH,
            session=session,
        )
        await ipp.execute(
            IppOperation.GET_PRINTER_ATTRIBUTES,
            {
                "operation-attributes-tag": {
                    "requested-attributes": DEFAULT_PRINTER_ATTRIBUTES,
                },
            },
        )

    request = mock_aiointercept.last_request
    assert request is not None
    assert request.headers.getall("Accept-Encoding") == ["identity"]


@pytest.mark.asyncio
async def test_internal_session(mock_aiointercept: aiointercept) -> None:
    """Test IPP response is handled correctly."""
    mock_aiointercept.post(
        f"http://{MATCH_DEFAULT_HOST}{DEFAULT_PRINTER_PATH}",
        status=200,
        headers={"Content-Type": "application/ipp"},
        body=load_fixture_binary("get-printer-attributes-epsonxp6000.bin"),
    )

    async with IPP(DEFAULT_PRINTER_URI) as ipp:
        response = await ipp.execute(
            IppOperation.GET_PRINTER_ATTRIBUTES,
            {
                "operation-attributes-tag": {
                    "requested-attributes": DEFAULT_PRINTER_ATTRIBUTES,
                },
            },
        )
        assert response["status-code"] == 0


@pytest.mark.asyncio
async def test_request_port(mock_aiointercept: aiointercept) -> None:
    """Test the IPP server running on non-standard port."""
    mock_aiointercept.post(
        f"http://{DEFAULT_PRINTER_HOST}:{NON_STANDARD_PORT}{DEFAULT_PRINTER_PATH}",
        status=200,
        headers={"Content-Type": "application/ipp"},
        body=load_fixture_binary("get-printer-attributes-epsonxp6000.bin"),
    )

    async with ClientSession() as session:
        ipp = IPP(
            host=DEFAULT_PRINTER_HOST,
            port=NON_STANDARD_PORT,
            base_path=DEFAULT_PRINTER_PATH,
            session=session,
        )
        response = await ipp.execute(
            IppOperation.GET_PRINTER_ATTRIBUTES,
            {
                "operation-attributes-tag": {
                    "requested-attributes": DEFAULT_PRINTER_ATTRIBUTES,
                },
            },
        )
        assert response["status-code"] == 0


@pytest.mark.asyncio
async def test_request_tls(mock_aiointercept: aiointercept) -> None:
    """Test the IPP server over TLS."""
    mock_aiointercept.post(
        f"https://{MATCH_DEFAULT_HOST}{DEFAULT_PRINTER_PATH}",
        status=200,
        headers={"Content-Type": "application/ipp"},
        body=load_fixture_binary("get-printer-attributes-epsonxp6000.bin"),
    )

    async with ClientSession() as session:
        ipp = IPP(
            host=DEFAULT_PRINTER_HOST,
            port=DEFAULT_PRINTER_PORT,
            tls=True,
            base_path=DEFAULT_PRINTER_PATH,
            session=session,
        )
        response = await ipp.execute(
            IppOperation.GET_PRINTER_ATTRIBUTES,
            {
                "operation-attributes-tag": {
                    "requested-attributes": DEFAULT_PRINTER_ATTRIBUTES,
                },
            },
        )
        assert response["status-code"] == 0


@pytest.mark.asyncio
async def test_timeout(mock_aiointercept: aiointercept) -> None:
    """Test request timeout from the IPP server."""

    # Faking a timeout by sleeping
    async def response_handler(*_: object, **__: object) -> CallbackResult:
        await asyncio.sleep(2)
        return CallbackResult(body="Timeout!", content_type="text/plain")

    route = mock_aiointercept.post(
        f"http://{MATCH_DEFAULT_HOST}{DEFAULT_PRINTER_PATH}",
        callback=response_handler,
    )

    async with ClientSession() as session:
        ipp = IPP(DEFAULT_PRINTER_URI, session=session, request_timeout=1)
        with pytest.raises(IPPConnectionError):
            assert await ipp.execute(
                IppOperation.GET_PRINTER_ATTRIBUTES,
                {
                    "operation-attributes-tag": {
                        "requested-attributes": DEFAULT_PRINTER_ATTRIBUTES,
                    },
                },
            )
    # aiointercept drops unmatched requests, which also raises
    # IPPConnectionError: make sure the slow handler was what timed out.
    assert route.call_count == 1


@pytest.mark.asyncio
async def test_http_error404(mock_aiointercept: aiointercept) -> None:
    """Test HTTP 404 response handling."""
    route = mock_aiointercept.post(
        f"http://{MATCH_DEFAULT_HOST}{DEFAULT_PRINTER_PATH}",
        body="Not Found!",
        content_type="text/plain",
        status=404,
    )

    async with ClientSession() as session:
        ipp = IPP(DEFAULT_PRINTER_URI, session=session)
        with pytest.raises(IPPError):
            assert await ipp.execute(
                IppOperation.GET_PRINTER_ATTRIBUTES,
                {
                    "operation-attributes-tag": {
                        "requested-attributes": DEFAULT_PRINTER_ATTRIBUTES,
                    },
                },
            )
    assert route.call_count == 1


@pytest.mark.asyncio
async def test_http_error426(mock_aiointercept: aiointercept) -> None:
    """Test HTTP 426 response handling."""
    mock_aiointercept.post(
        f"http://{MATCH_DEFAULT_HOST}{DEFAULT_PRINTER_PATH}",
        body="Upgrade Required",
        content_type="text/plain",
        headers={"Upgrade": "TLS/1.0, HTTP/1.1"},
        status=426,
    )

    async with ClientSession() as session:
        ipp = IPP(DEFAULT_PRINTER_URI, session=session)
        with pytest.raises(IPPConnectionUpgradeRequired):
            assert await ipp.execute(
                IppOperation.GET_PRINTER_ATTRIBUTES,
                {
                    "operation-attributes-tag": {
                        "requested-attributes": DEFAULT_PRINTER_ATTRIBUTES,
                    },
                },
            )


@pytest.mark.asyncio
async def test_http_error406_upgrade_tls(mock_aiointercept: aiointercept) -> None:
    """Test HTTP 406 with an Upgrade: TLS header is treated as upgrade required."""
    mock_aiointercept.post(
        f"http://{MATCH_DEFAULT_HOST}{DEFAULT_PRINTER_PATH}",
        body="<html><body><h1>406 Not Acceptable</h1></body></html>",
        headers={"Upgrade": "TLS/1.2, HTTP/1.1", "Content-Type": "text/html"},
        status=406,
    )

    async with ClientSession() as session:
        ipp = IPP(DEFAULT_PRINTER_URI, session=session)
        with pytest.raises(IPPConnectionUpgradeRequired):
            assert await ipp.execute(
                IppOperation.GET_PRINTER_ATTRIBUTES,
                {
                    "operation-attributes-tag": {
                        "requested-attributes": DEFAULT_PRINTER_ATTRIBUTES,
                    },
                },
            )


@pytest.mark.asyncio
async def test_http_error406_upgrade_tls_separate_lines(
    mock_aiointercept: aiointercept,
) -> None:
    """Test TLS is found when Upgrade spans several field lines."""
    mock_aiointercept.post(
        f"http://{MATCH_DEFAULT_HOST}{DEFAULT_PRINTER_PATH}",
        body="Not Acceptable",
        content_type="text/plain",
        headers=CIMultiDict([("Upgrade", "h2c"), ("Upgrade", "TLS/1.2")]),
        status=406,
    )

    async with ClientSession() as session:
        ipp = IPP(DEFAULT_PRINTER_URI, session=session)
        with pytest.raises(IPPConnectionUpgradeRequired) as err:
            await ipp.execute(
                IppOperation.GET_PRINTER_ATTRIBUTES,
                {
                    "operation-attributes-tag": {
                        "requested-attributes": DEFAULT_PRINTER_ATTRIBUTES,
                    },
                },
            )
        assert err.value.args[1] == {"upgrade": "h2c, TLS/1.2"}


@pytest.mark.asyncio
async def test_http_error406_without_upgrade(
    mock_aiointercept: aiointercept,
) -> None:
    """Test HTTP 406 without an Upgrade header stays a response error."""
    mock_aiointercept.post(
        f"http://{MATCH_DEFAULT_HOST}{DEFAULT_PRINTER_PATH}",
        body="Not Acceptable",
        content_type="text/plain",
        status=406,
    )

    async with ClientSession() as session:
        ipp = IPP(DEFAULT_PRINTER_URI, session=session)
        with pytest.raises(IPPResponseError):
            assert await ipp.execute(
                IppOperation.GET_PRINTER_ATTRIBUTES,
                {
                    "operation-attributes-tag": {
                        "requested-attributes": DEFAULT_PRINTER_ATTRIBUTES,
                    },
                },
            )


@pytest.mark.asyncio
async def test_http_error401_upgrade_tls_over_tls(
    mock_aiointercept: aiointercept,
) -> None:
    """Test a 4xx with an Upgrade: TLS header over TLS stays a response error."""
    mock_aiointercept.post(
        f"https://{MATCH_DEFAULT_HOST}{DEFAULT_PRINTER_PATH}",
        body="Unauthorized",
        content_type="text/plain",
        headers={"Upgrade": "TLS/1.2, HTTP/1.1"},
        status=401,
    )

    async with ClientSession() as session:
        ipp = IPP(
            host=DEFAULT_PRINTER_HOST,
            port=DEFAULT_PRINTER_PORT,
            tls=True,
            base_path=DEFAULT_PRINTER_PATH,
            session=session,
        )
        with pytest.raises(IPPResponseError):
            assert await ipp.execute(
                IppOperation.GET_PRINTER_ATTRIBUTES,
                {
                    "operation-attributes-tag": {
                        "requested-attributes": DEFAULT_PRINTER_ATTRIBUTES,
                    },
                },
            )


@pytest.mark.asyncio
async def test_unexpected_response(mock_aiointercept: aiointercept) -> None:
    """Test unexpected response handling."""
    mock_aiointercept.post(
        f"http://{MATCH_DEFAULT_HOST}{DEFAULT_PRINTER_PATH}",
        body="Surprise!",
        content_type="text/plain",
        status=200,
    )

    async with ClientSession() as session:
        ipp = IPP(DEFAULT_PRINTER_URI, session=session)
        with pytest.raises(IPPParseError):
            assert await ipp.execute(
                IppOperation.GET_PRINTER_ATTRIBUTES,
                {
                    "operation-attributes-tag": {
                        "requested-attributes": DEFAULT_PRINTER_ATTRIBUTES,
                    },
                },
            )


@pytest.mark.asyncio
async def test_ipp_error_0x0503(mock_aiointercept: aiointercept) -> None:
    """Test IPP Error 0x0503 response handling."""
    mock_aiointercept.post(
        f"http://{MATCH_DEFAULT_HOST}{DEFAULT_PRINTER_PATH}",
        status=200,
        headers={"Content-Type": "application/ipp"},
        body=load_fixture_binary("get-printer-attributes-error-0x0503.bin"),
    )

    async with ClientSession() as session:
        ipp = IPP(DEFAULT_PRINTER_URI, session=session)
        with pytest.raises(IPPVersionNotSupportedError):
            assert await ipp.execute(
                IppOperation.GET_PRINTER_ATTRIBUTES,
                {
                    "operation-attributes-tag": {
                        "requested-attributes": DEFAULT_PRINTER_ATTRIBUTES,
                    },
                },
            )
