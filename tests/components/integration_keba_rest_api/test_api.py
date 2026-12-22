"""Tests for the KEBA API client."""

import asyncio
import json
from unittest.mock import AsyncMock, MagicMock

import aiohttp
import pytest

from custom_components.integration_keba_rest_api.api import (
    KebaRestIntegrationApiClient,
    KebaRestIntegrationApiClientAuthenticationError,
    KebaRestIntegrationApiClientCommunicationError,
    KebaRestIntegrationApiClientError,
)


def make_client() -> tuple[KebaRestIntegrationApiClient, MagicMock]:
    """Create a client with a mock aiohttp session."""
    session = MagicMock()
    return KebaRestIntegrationApiClient(
        "wallbox.example", "admin", "secret", session
    ), session


async def test_login_and_refresh() -> None:
    """Test login stores tokens and refresh returns a new access token."""
    client, _session = make_client()
    client._api_wrapper = AsyncMock(
        side_effect=[
            {"accessToken": "access", "refreshToken": "refresh"},
            {"accessToken": "new-access"},
        ]
    )
    tokens = await client.async_login_jwt()
    assert tokens["refreshToken"] == "refresh"
    client.set_refresh_token("refresh")
    assert await client.async_refresh_jwt() == "new-access"
    assert client.get_refresh_token() == "refresh"


async def test_login_requires_tokens() -> None:
    """Test incomplete login responses raise authentication errors."""
    client, _session = make_client()
    client._api_wrapper = AsyncMock(return_value={"accessToken": "access"})
    with pytest.raises(KebaRestIntegrationApiClientAuthenticationError):
        await client.async_login_jwt()


async def test_refresh_requires_token_and_access() -> None:
    """Test refresh validation branches."""
    client, _session = make_client()
    with pytest.raises(KebaRestIntegrationApiClientError):
        await client.async_refresh_jwt()
    client.set_refresh_token("refresh")
    client._api_wrapper = AsyncMock(return_value={})
    with pytest.raises(KebaRestIntegrationApiClientError):
        await client.async_refresh_jwt()


@pytest.mark.parametrize(
    ("method", "args"),
    [
        ("async_get_all_wallboxes", ()),
        ("async_get_device_serial_number", ()),
        ("async_get_wallbox", ("123456",)),
        ("async_set_wallbox_start_charging", ("123456",)),
        ("async_set_wallbox_stop_charging", ("123456",)),
        ("async_get_api_version", ()),
        ("async_get_package_version", ()),
        ("async_get_version_changelog", ()),
        ("async_check_update_portal", ()),
        ("async_get_update_portal", ()),
        ("async_request_update", ({"location": "x"},)),
        ("async_get_update_request_status", ()),
        ("async_get_update_log", (50,)),
        ("async_get_latest_session", ("123456",)),
        ("async_get_pv_status", ()),
        ("async_start_boost", (600,)),
        ("async_stop_boost", ()),
    ],
)
async def test_endpoint_methods(method: str, args: tuple) -> None:
    """Test endpoint wrapper URLs and payload forwarding."""
    client, _session = make_client()
    client._api_wrapper = AsyncMock(return_value="OK")
    result = await getattr(client, method)(*args)
    expected = (
        None if method in ("async_get_latest_session", "async_get_pv_status") else "OK"
    )
    assert result == expected
    assert client._api_wrapper.await_count == 1


async def test_package_version_requires_string() -> None:
    """Test non-string package payload is ignored."""
    client, _session = make_client()
    client._api_wrapper = AsyncMock(return_value={"version": "1"})
    assert await client.async_get_package_version() is None


async def test_api_version_and_changelog_endpoints() -> None:
    """Test API version and Markdown changelog endpoint handling."""
    client, _session = make_client()
    client._api_wrapper = AsyncMock(
        side_effect=[" 2.5.0\n", "# Changelog\n\n## 2.5.1\n"]
    )

    assert await client.async_get_api_version() == "2.5.0"
    assert await client.async_get_version_changelog() == "# Changelog\n\n## 2.5.1\n"
    assert client._api_wrapper.await_args_list[0].kwargs == {
        "method": "get",
        "url": "https://wallbox.example/version",
    }
    assert client._api_wrapper.await_args_list[1].kwargs == {
        "method": "get",
        "url": "https://wallbox.example/version/changelog",
    }

    client._api_wrapper = AsyncMock(return_value={"unexpected": "payload"})
    assert await client.async_get_api_version() is None
    assert await client.async_get_version_changelog() is None


async def test_device_serial_number_response() -> None:
    """Test the API device serial endpoint handles valid and invalid data."""
    client, _session = make_client()
    client._api_wrapper = AsyncMock(return_value=" 19326885\n")
    assert await client.async_get_device_serial_number() == "19326885"
    client._api_wrapper.assert_awaited_once_with(
        method="get",
        url="https://wallbox.example/serialnumber",
        include_auth=False,
    )

    client._api_wrapper = AsyncMock(return_value=19326885)
    assert await client.async_get_device_serial_number() == "19326885"

    client._api_wrapper = AsyncMock(return_value={"serialNumber": "19326885"})
    assert await client.async_get_device_serial_number() is None

    client._api_wrapper = AsyncMock(return_value=True)
    assert await client.async_get_device_serial_number() is None


async def test_decode_response_variants() -> None:
    """Test JSON, text, empty, and 204 response decoding."""
    response = MagicMock(status=200)
    response.read = AsyncMock(return_value=json.dumps({"ok": True}).encode())
    assert await KebaRestIntegrationApiClient._decode_response(response) == {"ok": True}

    response.read = AsyncMock(return_value=b"plain text")
    assert await KebaRestIntegrationApiClient._decode_response(response) == "plain text"

    response.read = AsyncMock(return_value=b"19326885")
    assert await KebaRestIntegrationApiClient._decode_response(response) == 19326885

    response.read = AsyncMock(return_value=b"")
    assert await KebaRestIntegrationApiClient._decode_response(response) is None

    response.status = 204
    assert await KebaRestIntegrationApiClient._decode_response(response) is None


def test_verify_response() -> None:
    """Test authentication and HTTP status verification."""
    response = MagicMock(status=401)
    with pytest.raises(KebaRestIntegrationApiClientAuthenticationError):
        from custom_components.integration_keba_rest_api.api import (
            _verify_response_or_raise,
        )

        _verify_response_or_raise(response)
    response.status = 500
    response.raise_for_status.side_effect = aiohttp.ClientResponseError(
        MagicMock(), (), status=500
    )
    with pytest.raises(aiohttp.ClientResponseError):
        from custom_components.integration_keba_rest_api.api import (
            _verify_response_or_raise,
        )

        _verify_response_or_raise(response)


async def test_api_wrapper_communication_type_error() -> None:
    """Test resolver TypeError mapping."""
    client, _session = make_client()
    client._perform_request = AsyncMock(side_effect=TypeError("resolver"))
    with pytest.raises(KebaRestIntegrationApiClientCommunicationError):
        await client._api_wrapper("get", "https://wallbox.example")


async def test_api_wrapper_timeout() -> None:
    """Test timeout mapping."""
    client, _session = make_client()
    client._perform_request = AsyncMock(side_effect=TimeoutError("slow"))
    with pytest.raises(KebaRestIntegrationApiClientCommunicationError):
        await client._api_wrapper("get", "https://wallbox.example")


async def test_api_wrapper_unknown_error() -> None:
    """Test unexpected exception mapping."""
    client, _session = make_client()
    client._perform_request = AsyncMock(side_effect=RuntimeError("broken"))
    with pytest.raises(KebaRestIntegrationApiClientError):
        await client._api_wrapper("get", "https://wallbox.example")


async def test_api_wrapper_auth_relogin_and_retry() -> None:
    """Test auth recovery uses refresh/login and retries."""
    client, _session = make_client()
    client.set_refresh_token("refresh")
    client._perform_request = AsyncMock(
        side_effect=[
            KebaRestIntegrationApiClientAuthenticationError("bad"),
            {"ok": True},
        ]
    )
    client.async_refresh_jwt = AsyncMock(
        side_effect=lambda: setattr(client, "_accessToken", "new")
    )
    assert await client._api_wrapper("get", "https://wallbox.example") == {"ok": True}


async def test_perform_request_success() -> None:
    """Test successful request execution and status return."""
    client, session = make_client()
    response = MagicMock(status=200)
    response.raise_for_status = MagicMock()
    response.read = AsyncMock(return_value=b'{"ok": true}')
    session.request = AsyncMock(return_value=response)
    assert await client._perform_request(
        "get", "https://wallbox.example", return_status=True
    ) == ({"ok": True}, 200)


async def test_perform_request_timeout() -> None:
    """Test timeout exceptions are propagated."""
    client, session = make_client()
    session.request = AsyncMock(side_effect=TimeoutError("slow"))
    with pytest.raises(TimeoutError):
        await client._perform_request("get", "https://wallbox.example")


async def test_perform_request_enforces_timeout() -> None:
    """Test the request timeout interrupts a slow request."""
    client, session = make_client()

    async def slow_request(**_kwargs: object) -> None:
        await asyncio.sleep(1)

    session.request = slow_request
    with pytest.raises(TimeoutError):
        await client._perform_request("get", "https://wallbox.example", timeout=0.01)


async def test_perform_request_certificate_fallback() -> None:
    """Test certificate verification failures retry without SSL verification."""
    client, session = make_client()
    response = MagicMock(status=200)
    response.raise_for_status = MagicMock()
    response.read = AsyncMock(return_value=b"OK")
    session.request = AsyncMock(
        side_effect=[Exception("certificate verify failed"), response]
    )
    assert await client._perform_request("get", "https://wallbox.example") == "OK"
    assert session.request.await_count == 2
    assert session.request.await_args_list[1].kwargs["ssl"] is False


async def test_api_wrapper_auth_refresh_expired_relogin() -> None:
    """Test expired refresh falls back to username/password login."""
    client, _session = make_client()
    client.set_refresh_token("expired")
    client._perform_request = AsyncMock(
        side_effect=[
            KebaRestIntegrationApiClientAuthenticationError("bad"),
            {"ok": True},
        ]
    )
    client.async_refresh_jwt = AsyncMock(
        side_effect=KebaRestIntegrationApiClientAuthenticationError("expired")
    )
    client.async_login_jwt = AsyncMock(
        side_effect=lambda **_kwargs: setattr(client, "_accessToken", "new")
    )
    assert await client._api_wrapper("get", "https://wallbox.example") == {"ok": True}


async def test_api_wrapper_auth_without_recovery() -> None:
    """Test authentication is re-raised when recovery credentials are absent."""
    client = KebaRestIntegrationApiClient("wallbox.example", "", "", MagicMock())
    client._perform_request = AsyncMock(
        side_effect=KebaRestIntegrationApiClientAuthenticationError("bad")
    )
    with pytest.raises(KebaRestIntegrationApiClientAuthenticationError):
        await client._api_wrapper("get", "https://wallbox.example")


async def test_perform_request_certificate_retry_failure() -> None:
    """Test certificate fallback failures become communication errors."""
    client, session = make_client()
    session.request = AsyncMock(
        side_effect=[
            Exception("certificate verify failed"),
            Exception("insecure retry failed"),
        ]
    )
    with pytest.raises(KebaRestIntegrationApiClientCommunicationError):
        await client._perform_request("get", "https://wallbox.example")


async def test_perform_request_socket_error() -> None:
    """Test DNS socket failures become communication errors."""
    import socket

    client, session = make_client()
    session.request = AsyncMock(side_effect=socket.gaierror("dns"))
    with pytest.raises(KebaRestIntegrationApiClientCommunicationError):
        await client._perform_request("get", "https://wallbox.example")


async def test_api_wrapper_auth_not_applicable() -> None:
    """Test login and refresh requests re-raise authentication errors."""
    client, _session = make_client()
    client._perform_request = AsyncMock(
        side_effect=KebaRestIntegrationApiClientAuthenticationError("bad")
    )
    with pytest.raises(KebaRestIntegrationApiClientAuthenticationError):
        await client._api_wrapper(
            "post", "https://wallbox.example/v2/jwt/login", include_auth=False
        )


async def test_get_latest_session_query() -> None:
    """Test the latest-session query and URL encoding of the serial number."""
    client, _session = make_client()
    session = {"id": 1, "status": "CLOSED"}
    client._api_wrapper = AsyncMock(return_value={"sessions": [session, {"id": 0}]})
    assert await client.async_get_latest_session("12 3/4") == session
    kwargs = client._api_wrapper.await_args.kwargs
    assert kwargs["method"] == "get"
    url = kwargs["url"]
    assert url.startswith("https://wallbox.example/v2/sessions?")
    for part in (
        "offset=0",
        "limit=1",
        "orderField=SESSION_START_DATE",
        "orderDir=DESC",
        "filters=SOCKET_SERIAL_NUMBER%3D12+3%2F4",
    ):
        assert part in url


@pytest.mark.parametrize("payload", [{"sessions": []}, {}, "x", {"sessions": ["x"]}])
async def test_get_latest_session_empty_or_invalid(payload) -> None:
    """Test empty or unexpected session payloads mean there is no session."""
    client, _session = make_client()
    client._api_wrapper = AsyncMock(return_value=payload)
    assert await client.async_get_latest_session("123456") is None


async def test_start_boost_payload() -> None:
    """Test boost start/stop use the documented method, path and body."""
    client, _session = make_client()
    client._api_wrapper = AsyncMock(return_value={"acceptStatus": "ACCEPTED"})
    await client.async_start_boost(600)
    kwargs = client._api_wrapper.await_args.kwargs
    assert kwargs["method"] == "post"
    assert kwargs["url"] == "https://wallbox.example/v2/configs/lmgmt/boost"
    assert kwargs["data"] == {"duration": 600}
    await client.async_stop_boost()
    kwargs = client._api_wrapper.await_args.kwargs
    assert kwargs["method"] == "delete"
    assert kwargs["url"] == "https://wallbox.example/v2/configs/lmgmt/boost"
    assert "data" not in kwargs


@pytest.mark.parametrize("status", ["REJECTED", "NOT_FOUND", "FAILED"])
@pytest.mark.parametrize("method", ["async_start_boost", "async_stop_boost"])
async def test_boost_rejected_raises(method, status) -> None:
    """Test a not accepted response message is raised as an API error."""
    client, _session = make_client()
    client._api_wrapper = AsyncMock(
        return_value={"acceptStatus": status, "msg": "PV disabled"}
    )
    args = (600,) if method == "async_start_boost" else ()
    with pytest.raises(KebaRestIntegrationApiClientError, match="PV disabled"):
        await getattr(client, method)(*args)


async def test_get_pv_status() -> None:
    """Test the PV status endpoint path and payload pass-through."""
    client, _session = make_client()
    payload = {"pvStatus": "PV_NONE"}
    client._api_wrapper = AsyncMock(return_value=payload)
    assert await client.async_get_pv_status() == payload
    kwargs = client._api_wrapper.await_args.kwargs
    assert kwargs["method"] == "get"
    assert kwargs["url"] == "https://wallbox.example/v2/configs/lmgmt/pvstatus"


@pytest.mark.parametrize("payload", [None, "x", [1]])
async def test_get_pv_status_invalid(payload) -> None:
    """Test non-dict PV payloads are ignored."""
    client, _session = make_client()
    client._api_wrapper = AsyncMock(return_value=payload)
    assert await client.async_get_pv_status() is None


async def test_start_charging_with_token_id() -> None:
    """Test start charging adds an URL-encoded token id only when given."""
    client, _session = make_client()
    client._api_wrapper = AsyncMock(return_value={"serialNumber": "123"})
    await client.async_set_wallbox_start_charging("123")
    kwargs = client._api_wrapper.await_args.kwargs
    assert kwargs["method"] == "post"
    assert kwargs["url"] == "https://wallbox.example/v2/wallboxes/123/start-charging"
    await client.async_set_wallbox_start_charging("123", token_id="A2 D8&x=1")  # noqa: S106
    assert client._api_wrapper.await_args.kwargs["url"] == (
        "https://wallbox.example/v2/wallboxes/123/start-charging?id=A2+D8%26x%3D1"
    )


async def test_set_phases_request() -> None:
    """Test phase toggle uses the documented path, query and empty JSON body."""
    client, _session = make_client()
    client._api_wrapper = AsyncMock(return_value=None)
    for phases in (1, 3):
        await client.async_set_phases("123", phases)
        kwargs = client._api_wrapper.await_args.kwargs
        assert kwargs["method"] == "post"
        assert kwargs["url"] == (
            "https://wallbox.example/v2/wallboxes/123/phase-toggle"
            f"?numberOfPhases={phases}"
        )
        assert kwargs["data"] == {}


@pytest.mark.parametrize("phases", [0, 2, 4])
async def test_set_phases_invalid_value(phases) -> None:
    """Test unsupported phase counts are rejected before any request."""
    client, _session = make_client()
    client._api_wrapper = AsyncMock()
    with pytest.raises(ValueError, match="1 or 3"):
        await client.async_set_phases("123", phases)
    client._api_wrapper.assert_not_awaited()


async def test_set_phases_not_supported() -> None:
    """Test HTTP 405 from phase toggle is reported as not supported."""
    client, session = make_client()
    response = MagicMock(status=405)
    response.raise_for_status.side_effect = aiohttp.ClientResponseError(
        MagicMock(), (), status=405
    )
    session.request = AsyncMock(return_value=response)
    with pytest.raises(KebaRestIntegrationApiClientError, match="not supported"):
        await client.async_set_phases("123", 1)


async def test_set_phases_other_http_error() -> None:
    """Test other HTTP errors from phase toggle keep the communication error."""
    client, session = make_client()
    response = MagicMock(status=500)
    response.raise_for_status.side_effect = aiohttp.ClientResponseError(
        MagicMock(), (), status=500
    )
    session.request = AsyncMock(return_value=response)
    with pytest.raises(KebaRestIntegrationApiClientCommunicationError):
        await client.async_set_phases("123", 3)


async def test_unlock_wallbox_request() -> None:
    """Test unlock uses the documented method and path without a body."""
    client, _session = make_client()
    client._api_wrapper = AsyncMock(return_value={"acceptStatus": "ACCEPTED"})
    await client.async_unlock_wallbox("123")
    kwargs = client._api_wrapper.await_args.kwargs
    assert kwargs["method"] == "post"
    assert kwargs["url"] == "https://wallbox.example/v2/wallboxes/123/unlock"
    assert "data" not in kwargs


@pytest.mark.parametrize(
    ("method", "args"),
    [
        ("async_set_wallbox_start_charging", ("123",)),
        ("async_set_wallbox_stop_charging", ("123",)),
        ("async_set_phases", ("123", 1)),
        ("async_unlock_wallbox", ("123",)),
    ],
)
async def test_charging_actions_rejected_raise(method, args) -> None:
    """Test a not accepted response message is raised for charging actions."""
    client, _session = make_client()
    client._api_wrapper = AsyncMock(
        return_value={"acceptStatus": "REJECTED", "msg": "Charging in progress"}
    )
    with pytest.raises(KebaRestIntegrationApiClientError, match="Charging in"):
        await getattr(client, method)(*args)


async def test_get_max_current_profile() -> None:
    """Test the station max current profile path and payload pass-through."""
    client, _session = make_client()
    payload = {"name": "CPMP0", "items": []}
    client._api_wrapper = AsyncMock(return_value=payload)
    assert await client.async_get_max_current_profile() == payload
    kwargs = client._api_wrapper.await_args.kwargs
    assert kwargs["method"] == "get"
    assert kwargs["url"] == (
        "https://wallbox.example/v2/profiles/chargepointmaxprofilezero"
    )


@pytest.mark.parametrize("payload", [None, "x", [1]])
async def test_get_max_current_profile_invalid(payload) -> None:
    """Test a non-dict profile payload yields None."""
    client, _session = make_client()
    client._api_wrapper = AsyncMock(return_value=payload)
    assert await client.async_get_max_current_profile() is None


async def test_set_max_current_payload() -> None:
    """Test setting the limit writes one all-day, all-week item in mA."""
    client, _session = make_client()
    client._api_wrapper = AsyncMock(return_value={"name": "CPMP0"})
    await client.async_set_max_current(10)
    kwargs = client._api_wrapper.await_args.kwargs
    assert kwargs["method"] == "post"
    assert kwargs["url"] == (
        "https://wallbox.example/v2/profiles/chargepointmaxprofilezero"
    )
    assert kwargs["data"] == {
        "profileItems": [
            {
                "startTime": "00:00:00",
                "stopTime": "24:00:00",
                "maxCurrentOffered": 10000,
                "daysOfWeek": [
                    "MONDAY",
                    "TUESDAY",
                    "WEDNESDAY",
                    "THURSDAY",
                    "FRIDAY",
                    "SATURDAY",
                    "SUNDAY",
                ],
            }
        ]
    }


async def test_delete_profile_request() -> None:
    """Test deleting a profile URL-encodes its name."""
    client, _session = make_client()
    client._api_wrapper = AsyncMock(return_value={"acceptStatus": "ACCEPTED"})
    await client.async_delete_profile("My Profile/1")
    kwargs = client._api_wrapper.await_args.kwargs
    assert kwargs["method"] == "delete"
    assert kwargs["url"] == "https://wallbox.example/v2/profiles/My%20Profile%2F1"


@pytest.mark.parametrize(
    ("method", "args"),
    [("async_set_max_current", (10,)), ("async_delete_profile", ("CPMP0",))],
)
async def test_profile_writes_rejected_raise(method, args) -> None:
    """Test a not accepted response message is raised for profile writes."""
    client, _session = make_client()
    client._api_wrapper = AsyncMock(
        return_value={"acceptStatus": "REJECTED", "msg": "Invalid profile"}
    )
    with pytest.raises(KebaRestIntegrationApiClientError, match="Invalid profile"):
        await getattr(client, method)(*args)


@pytest.mark.parametrize(
    ("payload", "expected"),
    [
        (
            {"status": "STOPPED", "lastHearbeat": 0},
            {"status": "STOPPED", "lastHearbeat": 0},
        ),
        ({"status": "ONLINE"}, {"status": "ONLINE"}),
        ("x", None),
        (None, None),
    ],
)
async def test_get_ocpp_status(payload, expected) -> None:
    """Test the OCPP host status path and payload pass-through."""
    client, _session = make_client()
    client._api_wrapper = AsyncMock(return_value=payload)
    assert await client.async_get_ocpp_status() == expected
    kwargs = client._api_wrapper.await_args.kwargs
    assert kwargs["method"] == "get"
    assert kwargs["url"] == "https://wallbox.example/v2/configs/ocpp/status"


async def test_get_ocpp_config_allowlist() -> None:
    """Test only non-secret OCPP config keys leave the client."""
    client, _session = make_client()
    client._api_wrapper = AsyncMock(
        return_value={
            "configs": [
                {"key": "ocpp_version", "value": "OCPP_16_JSON"},
                {"key": "ocpp_charge_point_id", "value": "CP1"},
                {"key": "ocpp_central_system_address", "value": "cs.example"},
                {"key": "ocpp_central_system_port", "value": 443},
                {"key": "ocpp_security_profile", "value": "2"},
                {"key": "ocpp_central_system_authorization_key", "value": "s3cr3t"},
                {"key": "ocpp_default_token_id", "value": "TOKEN"},
                {"key": "ocpp_central_system_url", "value": "wss://u:p@cs"},
                {"value": "no key"},
                "x",
            ]
        }
    )
    assert await client.async_get_ocpp_config() == {
        "ocpp_version": "OCPP_16_JSON",
        "ocpp_charge_point_id": "CP1",
        "ocpp_central_system_address": "cs.example",
        "ocpp_central_system_port": 443,
        "ocpp_security_profile": "2",
    }
    kwargs = client._api_wrapper.await_args.kwargs
    assert kwargs["method"] == "get"
    assert kwargs["url"] == "https://wallbox.example/v2/configs/ocpp"


@pytest.mark.parametrize("payload", [None, "x", {}, {"configs": "x"}])
async def test_get_ocpp_config_invalid(payload) -> None:
    """Test an invalid OCPP config payload yields an empty dict."""
    client, _session = make_client()
    client._api_wrapper = AsyncMock(return_value=payload)
    assert await client.async_get_ocpp_config() == {}


async def test_get_max_current_profile_not_found() -> None:
    """Test HTTP 404 means no profile exists and yields None without error."""
    client, session = make_client()
    response = MagicMock(status=404)
    response.raise_for_status.side_effect = aiohttp.ClientResponseError(
        MagicMock(), (), status=404
    )
    session.request = AsyncMock(return_value=response)
    assert await client.async_get_max_current_profile() is None


async def test_get_max_current_profile_other_http_error() -> None:
    """Test other HTTP errors of the profile query are still raised."""
    client, session = make_client()
    response = MagicMock(status=500)
    response.raise_for_status.side_effect = aiohttp.ClientResponseError(
        MagicMock(), (), status=500
    )
    session.request = AsyncMock(return_value=response)
    with pytest.raises(KebaRestIntegrationApiClientCommunicationError):
        await client.async_get_max_current_profile()


@pytest.mark.parametrize(
    ("payload", "expected"),
    [
        (0.234, 0.234),
        (1, 1.0),
        ("0.234", 0.234),
        (" 0.3 ", 0.3),
        ("x", None),
        ("", None),
        (True, None),
        (None, None),
        ({"price": 0.2}, None),
        ("nan", None),
        ("inf", None),
    ],
)
async def test_get_price(payload, expected) -> None:
    """Test the price per kWh is read as a plain number."""
    client, _session = make_client()
    client._api_wrapper = AsyncMock(return_value=payload)
    assert await client.async_get_price() == expected
    kwargs = client._api_wrapper.await_args.kwargs
    assert kwargs["method"] == "get"
    assert kwargs["url"] == "https://wallbox.example/v2/configs/system/price"


@pytest.mark.parametrize("available", [True, False])
async def test_set_availability_request(available) -> None:
    """Test change availability sends a boolean body."""
    client, _session = make_client()
    client._api_wrapper = AsyncMock(return_value={"acceptStatus": "ACCEPTED"})
    await client.async_set_availability("123", available=available)
    kwargs = client._api_wrapper.await_args.kwargs
    assert kwargs["method"] == "post"
    assert kwargs["url"] == (
        "https://wallbox.example/v2/wallboxes/123/change-availability"
    )
    assert kwargs["data"] == {"available": available}


async def test_set_availability_rejected() -> None:
    """Test a rejected availability change raises an API error."""
    client, _session = make_client()
    client._api_wrapper = AsyncMock(
        return_value={"acceptStatus": "REJECTED", "msg": "Session active"}
    )
    with pytest.raises(KebaRestIntegrationApiClientError, match="Session active"):
        await client.async_set_availability("123", available=False)


async def test_request_update_rejected() -> None:
    """A rejected update request raises instead of starting status polling."""
    client, _session = make_client()
    client._api_wrapper = AsyncMock(
        return_value={"acceptStatus": "REJECTED", "msg": "Update running"}
    )
    with pytest.raises(KebaRestIntegrationApiClientError, match="Update running"):
        await client.async_request_update({"location": "x"})


async def test_request_update_accepted() -> None:
    """An accepted update request returns the response message."""
    client, _session = make_client()
    client._api_wrapper = AsyncMock(return_value={"acceptStatus": "ACCEPTED"})
    assert await client.async_request_update({"location": "x"}) == {
        "acceptStatus": "ACCEPTED"
    }
    assert client._api_wrapper.await_args.kwargs["timeout"] == 3600


@pytest.mark.parametrize(("status", "expected"), [(200, True), (404, False)])
async def test_is_update_locked(*, status: int, expected: bool) -> None:
    """HTTP 200 means a held update lock, HTTP 404 means none."""
    client, session = make_client()
    response = MagicMock(status=status)
    response.read = AsyncMock(return_value=b'{"acceptStatus": "ACCEPTED"}')
    if status == 404:
        response.raise_for_status.side_effect = aiohttp.ClientResponseError(
            MagicMock(), (), status=404
        )
    session.request = AsyncMock(return_value=response)
    assert await client.async_is_update_locked() is expected
    assert session.request.await_args.kwargs["method"] == "get"
    assert session.request.await_args.kwargs["url"] == (
        "https://wallbox.example/v2/updates/lock"
    )


async def test_is_update_locked_other_http_error() -> None:
    """Other HTTP errors of the lock query are raised."""
    client, session = make_client()
    response = MagicMock(status=500)
    response.raise_for_status.side_effect = aiohttp.ClientResponseError(
        MagicMock(), (), status=500
    )
    session.request = AsyncMock(return_value=response)
    with pytest.raises(KebaRestIntegrationApiClientCommunicationError):
        await client.async_is_update_locked()
