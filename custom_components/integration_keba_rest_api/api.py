"""Sample API Client."""

from __future__ import annotations

import asyncio
import json
import math
import socket
import ssl
from http import HTTPStatus
from typing import Any
from urllib.parse import quote, urlencode, urlparse

import aiohttp  # type: ignore[import]

# Default request timeout in seconds
_DEFAULT_REQUEST_TIMEOUT = 10
_UPDATE_REQUEST_TIMEOUT = 3600


class KebaRestIntegrationApiClientError(Exception):
    """Exception to indicate a general API error."""


class KebaRestIntegrationApiClientCommunicationError(
    KebaRestIntegrationApiClientError,
):
    """Exception to indicate a communication error."""


class KebaRestIntegrationApiClientAuthenticationError(
    KebaRestIntegrationApiClientError,
):
    """Exception to indicate an authentication error."""


def _verify_response_or_raise(response: aiohttp.ClientResponse) -> None:
    """Verify that the response is valid."""
    if response.status in (401, 403):
        msg = "Invalid credentials"
        raise KebaRestIntegrationApiClientAuthenticationError(
            msg,
        )
    response.raise_for_status()


_ACCEPTED = "ACCEPTED"
_SUPPORTED_PHASE_COUNTS = (1, 3)
_OCPP_CONFIG_KEYS = frozenset(
    {
        "ocpp_version",
        "ocpp_charge_point_id",
        "ocpp_central_system_address",
        "ocpp_central_system_port",
        "ocpp_security_profile",
    }
)
_ALL_DAYS = [
    "MONDAY",
    "TUESDAY",
    "WEDNESDAY",
    "THURSDAY",
    "FRIDAY",
    "SATURDAY",
    "SUNDAY",
]


def _raise_if_not_accepted(resp: Any) -> None:
    """Raise if a V2ResponseMessage reports that the request was not accepted."""
    if not isinstance(resp, dict):
        return
    status = resp.get("acceptStatus")
    if status is not None and status != _ACCEPTED:
        msg = f"Request {status}: {resp.get('msg') or 'no details'}"
        raise KebaRestIntegrationApiClientError(msg)


def _is_http_status(exc: Exception, status: HTTPStatus) -> bool:
    """Return True if a communication error was caused by the given HTTP status."""
    cause = exc.__cause__
    return isinstance(cause, aiohttp.ClientResponseError) and cause.status == status


class KebaRestIntegrationApiClient:
    """Sample API Client with JWT support for login and refresh."""

    def __init__(
        self,
        url: str,
        username: str,
        password: str,
        session: aiohttp.ClientSession,
    ) -> None:
        """Sample API Client."""
        # Ensure URL has a scheme; default to https if missing
        parsed = urlparse(url)
        if not parsed.scheme:
            url = "https://" + url
        self._url = url.removesuffix("/")
        self._username = username
        self._password = password
        self._session = session

        # Tokens obtained via /v2/jwt/login and /v2/jwt/refresh
        self._accessToken: str | None = None
        self._refreshToken: str | None = None

    async def async_get_all_wallboxes(self) -> Any:
        """
        Get all wallboxes from the API using the access token if available.

        API: GET /v2/wallboxes
        Contract: docs/keba-rest-api/openapi_pretty.json
        """
        return await self._api_wrapper(
            method="get",
            url=self._url + "/v2/wallboxes",
        )

    async def async_get_device_serial_number(self) -> str | None:
        """Return the serial number of the device serving this API."""
        response = await self._api_wrapper(
            method="get",
            url=self._url + "/serialnumber",
            include_auth=False,
        )
        if isinstance(response, str):
            return response.strip() or None
        if isinstance(response, int) and not isinstance(response, bool):
            return str(response)
        return None

    async def async_get_wallbox(self, serial_number: str) -> Any:
        """
        Get complete wallbox information from the API using the access token.

        API: GET /v2/wallboxes/{serialNumber}
        Contract: docs/keba-rest-api/openapi_pretty.json
        """
        return await self._api_wrapper(
            method="get",
            url=self._url + "/v2/wallboxes/" + serial_number,
        )

    async def async_get_latest_session(self, serial_number: str) -> dict | None:
        """
        Get the most recent charging session of a wallbox, or None if none exists.

        API: GET /v2/sessions?offset=0&limit=1&orderField=SESSION_START_DATE
             &orderDir=DESC&filters=SOCKET_SERIAL_NUMBER=<serialNumber>
        Contract: docs/keba-rest-api/openapi_pretty.json (V2SessionList)
        """
        query = urlencode(
            {
                "offset": 0,
                "limit": 1,
                "orderField": "SESSION_START_DATE",
                "orderDir": "DESC",
                "filters": f"SOCKET_SERIAL_NUMBER={serial_number}",
            }
        )
        resp = await self._api_wrapper(
            method="get",
            url=f"{self._url}/v2/sessions?{query}",
        )
        sessions = resp.get("sessions") if isinstance(resp, dict) else None
        if not isinstance(sessions, list) or not sessions:
            return None
        latest = sessions[0]
        return latest if isinstance(latest, dict) else None

    async def async_get_pv_status(self) -> dict | None:
        """
        Get the PV charging status of the charging station.

        API: GET /v2/configs/lmgmt/pvstatus
        Contract: docs/keba-rest-api/openapi_pretty.json (V2PVStatusResponse)
        """
        resp = await self._api_wrapper(
            method="get",
            url=self._url + "/v2/configs/lmgmt/pvstatus",
        )
        return resp if isinstance(resp, dict) else None

    async def async_get_max_current_profile(self) -> dict | None:
        """
        Get the station-wide ChargePointMaxProfile with stack level 0.

        API: GET /v2/profiles/chargepointmaxprofilezero
        Contract: docs/keba-rest-api/openapi_pretty.json (v2Profile; 404 if
        no such profile exists, returned as None). maxCurrentOffered of each
        item is in mA.
        """
        try:
            resp = await self._api_wrapper(
                method="get",
                url=self._url + "/v2/profiles/chargepointmaxprofilezero",
            )
        except KebaRestIntegrationApiClientCommunicationError as exc:
            if _is_http_status(exc, HTTPStatus.NOT_FOUND):
                return None
            raise
        return resp if isinstance(resp, dict) else None

    async def async_set_max_current(self, current_a: int) -> Any:
        """
        Limit the station to current_a ampere, all day on every day.

        API: POST /v2/profiles/chargepointmaxprofilezero with V2ProfileItemList
        Contract: docs/keba-rest-api/openapi_pretty.json (200 v2Profile or
        202 V2ResponseMessage). numberOfPhases is omitted so the phases in use
        stay unchanged.
        """
        resp = await self._api_wrapper(
            method="post",
            url=self._url + "/v2/profiles/chargepointmaxprofilezero",
            data={
                "profileItems": [
                    {
                        "startTime": "00:00:00",
                        "stopTime": "24:00:00",
                        "maxCurrentOffered": current_a * 1000,
                        "daysOfWeek": list(_ALL_DAYS),
                    }
                ]
            },
        )
        _raise_if_not_accepted(resp)
        return resp

    async def async_delete_profile(self, name: str) -> Any:
        """
        Delete a charging profile by its unique name.

        API: DELETE /v2/profiles/{name}
        Contract: docs/keba-rest-api/openapi_pretty.json (V2ResponseMessage)
        """
        resp = await self._api_wrapper(
            method="delete",
            url=self._url + "/v2/profiles/" + quote(name, safe=""),
        )
        _raise_if_not_accepted(resp)
        return resp

    async def async_get_ocpp_status(self) -> dict | None:
        """
        Get the status of the OCPP backend connection.

        API: GET /v2/configs/ocpp/status
        Contract: docs/keba-rest-api/openapi_pretty.json (V2HostStatus with
        status ONLINE, OFFLINE, STOPPED or PENDING and lastHearbeat in ms)
        """
        resp = await self._api_wrapper(
            method="get",
            url=self._url + "/v2/configs/ocpp/status",
        )
        return resp if isinstance(resp, dict) else None

    async def async_get_ocpp_config(self) -> dict[str, Any]:
        """
        Get the non-secret OCPP configuration values.

        API: GET /v2/configs/ocpp
        Contract: docs/keba-rest-api/openapi_pretty.json
        (V2ConfigurationResponse). Only keys in _OCPP_CONFIG_KEYS are kept, so
        secrets such as the authorization key never leave the client.
        """
        resp = await self._api_wrapper(
            method="get",
            url=self._url + "/v2/configs/ocpp",
        )
        configs = resp.get("configs") if isinstance(resp, dict) else None
        if not isinstance(configs, list):
            return {}
        return {
            pair["key"]: pair.get("value")
            for pair in configs
            if isinstance(pair, dict) and pair.get("key") in _OCPP_CONFIG_KEYS
        }

    async def async_get_price(self) -> float | None:
        """
        Get the configured price per kWh (without currency).

        API: GET /v2/configs/system/price
        Contract: docs/keba-rest-api/openapi_pretty.json (plain number such as
        0.234, no documented 2xx schema; 400 V2ResponseMessage)
        """
        resp = await self._api_wrapper(
            method="get",
            url=self._url + "/v2/configs/system/price",
        )
        if isinstance(resp, bool):
            return None
        if isinstance(resp, (int, float)):
            price = float(resp)
        elif isinstance(resp, str):
            try:
                price = float(resp.strip())
            except ValueError:
                return None
        else:
            return None
        return price if math.isfinite(price) else None

    async def async_set_availability(
        self, serial_number: str, *, available: bool
    ) -> Any:
        """
        Make a wallbox available or put it out of order.

        API: POST /v2/wallboxes/{serialNumber}/change-availability
        Contract: docs/keba-rest-api/openapi_pretty.json (V2AvailabilityState
        body {"available": bool}; V2ResponseMessage)
        """
        resp = await self._api_wrapper(
            method="post",
            url=self._url + "/v2/wallboxes/" + serial_number + "/change-availability",
            data={"available": available},
        )
        _raise_if_not_accepted(resp)
        return resp

    async def async_start_boost(self, duration: int) -> Any:
        """
        Boost the charging session for the given number of seconds.

        API: POST /v2/configs/lmgmt/boost with V2PVBoostRequest {"duration": s}
        Contract: docs/keba-rest-api/openapi_pretty.json (V2ResponseMessage)
        """
        resp = await self._api_wrapper(
            method="post",
            url=self._url + "/v2/configs/lmgmt/boost",
            data={"duration": duration},
        )
        _raise_if_not_accepted(resp)
        return resp

    async def async_stop_boost(self) -> Any:
        """
        Cancel a running boost.

        API: DELETE /v2/configs/lmgmt/boost
        Contract: docs/keba-rest-api/openapi_pretty.json (V2ResponseMessage)
        """
        resp = await self._api_wrapper(
            method="delete",
            url=self._url + "/v2/configs/lmgmt/boost",
        )
        _raise_if_not_accepted(resp)
        return resp

    async def async_set_wallbox_start_charging(
        self, serial_number: str, token_id: str | None = None
    ) -> Any:
        """
        Start charging on a wallbox, optionally authorized by an RFID token id.

        API: POST /v2/wallboxes/{serialNumber}/start-charging[?id=<token>]
        Contract: docs/keba-rest-api/openapi_pretty.json (v2Wallbox)
        """
        url = self._url + "/v2/wallboxes/" + serial_number + "/start-charging"
        if token_id:
            url += "?" + urlencode({"id": token_id})
        resp = await self._api_wrapper(method="post", url=url)
        _raise_if_not_accepted(resp)
        return resp

    async def async_set_wallbox_stop_charging(self, serial_number: str) -> Any:
        """
        Stop charging on a wallbox.

        API: POST /v2/wallboxes/{serialNumber}/stop-charging
        Contract: docs/keba-rest-api/openapi_pretty.json (v2Wallbox)
        """
        resp = await self._api_wrapper(
            method="post",
            url=self._url + "/v2/wallboxes/" + serial_number + "/stop-charging",
        )
        _raise_if_not_accepted(resp)
        return resp

    async def async_set_phases(self, serial_number: str, number_of_phases: int) -> Any:
        """
        Switch the number of phases a wallbox charges with (1 or 3).

        API: POST /v2/wallboxes/{serialNumber}/phase-toggle?numberOfPhases=<n>
        Contract: docs/keba-rest-api/openapi_pretty.json (V2ResponseMessage;
        405 when the wallbox cannot switch phases, no documented 2xx body)
        """
        if number_of_phases not in _SUPPORTED_PHASE_COUNTS:
            msg = f"Number of phases must be 1 or 3, got {number_of_phases}"
            raise ValueError(msg)
        url = (
            self._url
            + "/v2/wallboxes/"
            + serial_number
            + "/phase-toggle?"
            + urlencode({"numberOfPhases": number_of_phases})
        )
        try:
            resp = await self._api_wrapper(method="post", url=url, data={})
        except KebaRestIntegrationApiClientCommunicationError as exc:
            if _is_http_status(exc, HTTPStatus.METHOD_NOT_ALLOWED):
                msg = "Phase switching is not supported by this wallbox."
                raise KebaRestIntegrationApiClientError(msg) from exc
            raise
        _raise_if_not_accepted(resp)
        return resp

    async def async_unlock_wallbox(self, serial_number: str) -> Any:
        """
        Unlock the charging cable of a wallbox.

        API: POST /v2/wallboxes/{serialNumber}/unlock
        Contract: docs/keba-rest-api/openapi_pretty.json (V2ResponseMessage)
        """
        resp = await self._api_wrapper(
            method="post",
            url=self._url + "/v2/wallboxes/" + serial_number + "/unlock",
        )
        _raise_if_not_accepted(resp)
        return resp

    async def async_get_package_version(self) -> str | None:
        """Get the currently installed KEBA package version."""
        response = await self._api_wrapper(
            method="get",
            url=self._url + "/package-version",
        )
        if isinstance(response, str):
            return response
        return None

    async def async_get_api_version(self) -> str | None:
        """Get the version of the KEBA REST API."""
        response = await self._api_wrapper(
            method="get",
            url=self._url + "/version",
        )
        if isinstance(response, str):
            return response.strip() or None
        return None

    async def async_get_version_changelog(self) -> str | None:
        """Get the REST API changelog in Markdown format."""
        response = await self._api_wrapper(
            method="get",
            url=self._url + "/version/changelog",
        )
        if isinstance(response, str):
            return response
        return None

    async def async_check_update_portal(self) -> Any:
        """Request a fresh update check from the KEBA update portal."""
        return await self._api_wrapper(
            method="post",
            url=self._url + "/v2/updates/portal/check",
        )

    async def async_get_update_portal(self) -> Any:
        """Get the cached update information from the KEBA update portal."""
        return await self._api_wrapper(
            method="get",
            url=self._url + "/v2/updates/portal",
        )

    async def async_get_update_portal_with_status(self) -> tuple[Any, int]:
        """Get cached update information together with the HTTP status."""
        return await self._api_wrapper(
            method="get",
            url=self._url + "/v2/updates/portal",
            return_status=True,
        )

    async def async_request_update(self, payload: dict[str, Any]) -> Any:
        """Start installation of the update described by the portal payload."""
        resp = await self._api_wrapper(
            method="post",
            url=self._url + "/v2/updates/request",
            data=payload,
            timeout=_UPDATE_REQUEST_TIMEOUT,
        )
        _raise_if_not_accepted(resp)
        return resp

    async def async_get_update_request_status(self) -> Any:
        """Get the status of an update started through the request endpoint."""
        return await self._api_wrapper(
            method="get",
            url=self._url + "/v2/updates/request/status",
        )

    async def async_is_update_locked(self) -> bool:
        """
        Return whether a firmware update currently holds the update lock.

        API: GET /v2/updates/lock
        Contract: docs/keba-rest-api/openapi_pretty.json (200 while an update
        process runs, 404 once it finished, successful or not).
        """
        try:
            await self._api_wrapper(
                method="get",
                url=self._url + "/v2/updates/lock",
            )
        except KebaRestIntegrationApiClientCommunicationError as exc:
            if _is_http_status(exc, HTTPStatus.NOT_FOUND):
                return False
            raise
        return True

    async def async_get_update_log(self, count: int = 50) -> Any:
        """Get a bounded number of update log lines, newest first."""
        bounded_count = max(1, min(count, 200))
        return await self._api_wrapper(
            method="get",
            url=f"{self._url}/v2/updates/log?count={bounded_count}",
        )

    async def async_login_jwt(
        self, username: str | None = None, password: str | None = None
    ) -> dict:
        """
        Login with username/password and store access and refresh tokens.

        If username/password are not provided, falls back to values given at init.
        Raises KebaRestIntegrationApiClientAuthenticationError on auth failure.
        Returns a dict with 'accessToken' and 'refreshToken'.

        API: POST /v2/jwt/login
        Contract: docs/keba-rest-api/openapi_pretty.json
        """
        body = {
            "username": username or self._username,
            "password": password or self._password,
        }
        resp = await self._api_wrapper(
            method="post",
            url=self._url + "/v2/jwt/login",
            data=body,
            include_auth=False,
        )

        # Expect accessToken and refreshToken in response
        access = resp.get("accessToken") if isinstance(resp, dict) else None
        refresh = resp.get("refreshToken") if isinstance(resp, dict) else None
        if not access or not refresh:
            msg = "Login did not return accessToken and refreshToken"
            raise KebaRestIntegrationApiClientAuthenticationError(msg, resp)

        self._accessToken = access
        self._refreshToken = refresh
        return {"accessToken": access, "refreshToken": refresh}

    def set_refresh_token(self, token: str | None) -> None:
        """Set the refresh token on the client (used when loading persisted token)."""
        self._refreshToken = token

    def get_refresh_token(self) -> str | None:
        """Get currently stored refresh token (may be None)."""
        return self._refreshToken

    async def async_refresh_jwt(self) -> str:
        """
        Refresh the access token using the stored refresh token.

        Returns the new access token. Raises KebaRestIntegrationApiClientError
        if no refresh token is available or the refresh fails.

        API: POST /v2/jwt/refresh
        Contract: docs/keba-rest-api/openapi_pretty.json
        """
        if not self._refreshToken:
            msg = "No refresh token available"
            raise KebaRestIntegrationApiClientError(msg)

        headers = {"Authorization": f"Bearer {self._refreshToken}"}
        resp = await self._api_wrapper(
            method="post",
            url=self._url + "/v2/jwt/refresh",
            headers=headers,
            include_auth=False,
        )

        access = resp.get("accessToken") if isinstance(resp, dict) else None
        if not access:
            msg = "Refresh did not return new accessToken"
            raise KebaRestIntegrationApiClientError(msg)

        self._accessToken = access
        return access

    async def _perform_request(  # noqa: PLR0913
        self,
        method: str,
        url: str,
        *,
        headers: dict | None = None,
        data: dict | None = None,
        timeout: float = _DEFAULT_REQUEST_TIMEOUT,  # noqa: ASYNC109
        return_status: bool = False,
    ) -> Any:
        """
        Perform a single request.

        Retries once with SSL verification disabled on certificate
        verification failures (equivalent to `curl --insecure`).
        """
        try:
            async with asyncio.timeout(timeout):
                response = await self._session.request(
                    method=method,
                    url=url,
                    headers=headers,
                    json=data,
                )
                _verify_response_or_raise(response)
                body = await self._decode_response(response)
                return (body, response.status) if return_status else body
        except KebaRestIntegrationApiClientAuthenticationError:
            # Propagate authentication errors to be handled by caller
            raise
        except TimeoutError:
            # Propagate timeout to be handled by caller
            raise
        except Exception as exc:  # pylint: disable=broad-except
            # If this looks like a certificate verification failure, retry insecure once
            exc_name = exc.__class__.__name__
            exc_str = str(exc).lower()
            is_cert_error = (
                isinstance(exc, ssl.SSLCertVerificationError)
                or exc_name == "ClientConnectorCertificateError"
                or "certificate" in exc_str
                or "certificate verify failed" in exc_str
            )

            if is_cert_error:
                try:
                    async with asyncio.timeout(timeout):
                        response = await self._session.request(
                            method=method,
                            url=url,
                            headers=headers,
                            json=data,
                            ssl=False,
                        )
                        _verify_response_or_raise(response)
                        body = await self._decode_response(response)
                        return (body, response.status) if return_status else body
                except Exception as exc2:
                    msg2 = (
                        f"Error fetching information using insecure SSL mode - {exc2}"
                    )
                    raise KebaRestIntegrationApiClientCommunicationError(msg2) from exc2

            # Non-SSL-related client errors
            if isinstance(exc, (aiohttp.ClientError, socket.gaierror)):
                msg = f"Error fetching information - {exc}"
                raise KebaRestIntegrationApiClientCommunicationError(msg) from exc

            # Re-raise anything else so outer handler can manage it
            raise

    @staticmethod
    async def _decode_response(response: aiohttp.ClientResponse) -> Any:
        """Decode JSON responses while accepting empty successful responses."""
        if response.status == HTTPStatus.NO_CONTENT:
            return None

        body = await response.read()
        if not body:
            return None
        try:
            return json.loads(body)
        except json.JSONDecodeError:
            return body.decode().strip()

    async def _api_wrapper(  # noqa: PLR0913
        self,
        method: str,
        url: str,
        *,
        data: dict | None = None,
        headers: dict | None = None,
        include_auth: bool = True,
        timeout: float = _DEFAULT_REQUEST_TIMEOUT,  # noqa: ASYNC109
        return_status: bool = False,
    ) -> Any:
        """
        Get information from the API.

        Adds Authorization header automatically if an access token is present
        and include_auth is True. For login and refresh calls, callers should
        set include_auth=False so we do not attach an access token.
        """
        try:
            req_headers = dict(headers or {})
            if (
                include_auth
                and self._accessToken
                and "Authorization" not in req_headers
            ):
                req_headers["Authorization"] = f"Bearer {self._accessToken}"

            # Perform the request (includes a single insecure retry on cert failures)
            return await self._perform_request(
                method,
                url,
                headers=req_headers,
                data=data,
                timeout=timeout,
                return_status=return_status,
            )

        except TimeoutError as exception:
            msg = f"Timeout error fetching information - {exception}"
            raise KebaRestIntegrationApiClientCommunicationError(
                msg,
            ) from exception
        except KebaRestIntegrationApiClientAuthenticationError:
            if include_auth:
                if self._refreshToken:
                    try:
                        await self.async_refresh_jwt()
                    except KebaRestIntegrationApiClientAuthenticationError:
                        # Refresh token expired; re-login with stored credentials
                        await self.async_login_jwt()
                elif self._username and self._password:
                    # No refresh token; try a direct re-login
                    await self.async_login_jwt()
                else:
                    # No credentials available to recover; re-raise
                    raise

                # Retry the original request with the new access token
                req_headers = dict(headers or {})
                if self._accessToken and "Authorization" not in req_headers:
                    req_headers["Authorization"] = f"Bearer {self._accessToken}"

                return await self._perform_request(
                    method,
                    url,
                    headers=req_headers,
                    data=data,
                    timeout=timeout,
                    return_status=return_status,
                )

            # Auth not applicable for this request; re-raise
            raise
        except KebaRestIntegrationApiClientCommunicationError:
            # Preserve communication errors so config flow can map to "connection"
            raise
        except TypeError as exception:
            # Handle resolver TypeError (aiodns/pycares mismatch)
            msg = (
                f"Communication error during DNS resolution - {exception}. "
                "This can be caused by incompatible versions of 'aiodns' "
                "and 'pycares'. Try installing compatible versions, e.g. "
                "'pip install --upgrade aiodns pycares', or run without aiodns."
            )
            raise KebaRestIntegrationApiClientCommunicationError(msg) from exception
        except Exception as exception:  # pylint: disable=broad-except
            msg = f"Something really wrong happened! - {exception}"
            raise KebaRestIntegrationApiClientError(
                msg,
            ) from exception
