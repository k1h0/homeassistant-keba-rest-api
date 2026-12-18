# ruff: noqa: INP001
"""Authenticate to the KEBA v2 API and securely store JWT tokens."""

from __future__ import annotations

import argparse
import getpass
import json
import os
import ssl
import stat
import sys
import tempfile
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlparse
from urllib.request import Request, urlopen

DEFAULT_TOKEN_FILE = (
    Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
    / "keba-rest-api"
    / "tokens.json"
)


class AuthError(RuntimeError):
    """Raised when authentication or token handling fails."""


def _validate_url(url: str) -> str:
    try:
        parsed = urlparse(url)
        port = parsed.port
    except ValueError as exc:
        message = "Provide a valid wallbox base URL"
        raise AuthError(message) from exc
    if (
        parsed.scheme not in {"http", "https"}
        or not parsed.hostname
        or port == 0
        or parsed.username is not None
        or parsed.password is not None
        or parsed.query
        or parsed.fragment
    ):
        message = "Provide a base URL using http(s), without query or fragment"
        raise AuthError(message)
    return url.rstrip("/")


def _request(
    url: str,
    *,
    payload: dict[str, str] | None = None,
    bearer_token: str | None = None,
    insecure: bool = False,
) -> dict[str, object]:
    headers = {"Accept": "application/json"}
    body = None
    if payload is not None:
        headers["Content-Type"] = "application/json"
        body = json.dumps(payload).encode("utf-8")
    if bearer_token is not None:
        headers["Authorization"] = f"Bearer {bearer_token}"

    request = Request(url, data=body, headers=headers, method="POST")  # noqa: S310
    if insecure:
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        context.check_hostname = False
        context.verify_mode = ssl.CERT_NONE
    else:
        context = ssl.create_default_context()
    try:
        with urlopen(request, timeout=15, context=context) as response:  # noqa: S310
            result = json.loads(response.read())
    except HTTPError as exc:
        message = f"API request failed with HTTP {exc.code}"
        raise AuthError(message) from exc
    except URLError as exc:
        message = f"Unable to reach the wallbox: {exc.reason}"
        raise AuthError(message) from exc
    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        message = "API returned an invalid JSON response"
        raise AuthError(message) from exc

    if not isinstance(result, dict):
        message = "API returned an unexpected response"
        raise AuthError(message)
    return result


def _read_tokens(path: Path) -> dict[str, str]:
    try:
        if os.name == "posix" and stat.S_IMODE(path.stat().st_mode) & 0o077:
            message = f"Token file permissions are too open: {path} (expected 0600)"
            raise AuthError(message)
        tokens = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        message = f"No saved tokens at {path}; run the login command first"
        raise AuthError(message) from exc
    except json.JSONDecodeError as exc:
        message = f"Token file is not valid JSON: {path}"
        raise AuthError(message) from exc

    if not isinstance(tokens, dict) or not all(
        isinstance(tokens.get(key), str) and tokens[key]
        for key in ("url", "accessToken", "refreshToken")
    ):
        message = f"Token file is missing required values: {path}"
        raise AuthError(message)
    return tokens


def _write_tokens(path: Path, tokens: dict[str, str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    if os.name == "posix" and stat.S_IMODE(path.parent.stat().st_mode) & 0o077:
        message = (
            f"Token directory permissions are too open: {path.parent} "
            "(expected 0700)"
        )
        raise AuthError(message)

    descriptor, temporary_name = tempfile.mkstemp(
        prefix=".tokens-", dir=path.parent
    )
    temporary_path = Path(temporary_name)
    try:
        if os.name == "posix":
            os.fchmod(descriptor, 0o600)
        with os.fdopen(descriptor, "w", encoding="utf-8") as token_file:
            json.dump(tokens, token_file)
            token_file.write("\n")
            token_file.flush()
            os.fsync(token_file.fileno())
        temporary_path.replace(path)
    finally:
        temporary_path.unlink(missing_ok=True)


def _required_token(response: dict[str, object], key: str) -> str:
    token = response.get(key)
    if not isinstance(token, str) or not token:
        message = f"API response did not contain {key}"
        raise AuthError(message)
    return token


def _login(args: argparse.Namespace) -> None:
    url = _validate_url(args.url)
    username = input("Username: ")
    password = getpass.getpass("Password: ")
    if not username or not password:
        message = "Username and password must not be empty"
        raise AuthError(message)

    response = _request(
        f"{url}/v2/jwt/login",
        payload={"username": username, "password": password},
        insecure=args.insecure,
    )
    tokens = {
        "url": url,
        "accessToken": _required_token(response, "accessToken"),
        "refreshToken": _required_token(response, "refreshToken"),
    }
    _write_tokens(args.token_file, tokens)
    sys.stderr.write(
        f"Access and refresh tokens saved securely to {args.token_file}\n"
    )


def _refresh(args: argparse.Namespace) -> None:
    tokens = _read_tokens(args.token_file)
    url = _validate_url(tokens["url"])
    response = _request(
        f"{url}/v2/jwt/refresh",
        bearer_token=tokens["refreshToken"],
        insecure=args.insecure,
    )
    tokens["accessToken"] = _required_token(response, "accessToken")
    refresh_token = response.get("refreshToken")
    if isinstance(refresh_token, str) and refresh_token:
        tokens["refreshToken"] = refresh_token
    _write_tokens(args.token_file, tokens)
    sys.stderr.write(f"Access token refreshed and saved to {args.token_file}\n")


def _add_common_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--token-file",
        type=Path,
        default=DEFAULT_TOKEN_FILE,
        help=f"Private token storage file (default: {DEFAULT_TOKEN_FILE})",
    )
    parser.add_argument(
        "--insecure",
        action="store_true",
        help=(
            "Disable TLS certificate verification (only for trusted "
            "self-signed wallboxes)"
        ),
    )


def main() -> int:
    """Run the selected authentication command."""
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)

    login_parser = commands.add_parser("login", help="Log in and save both tokens")
    _add_common_arguments(login_parser)
    login_parser.add_argument("--url", required=True, help="Wallbox base URL")

    refresh_parser = commands.add_parser(
        "refresh", help="Refresh and save the access token"
    )
    _add_common_arguments(refresh_parser)

    token_parser = commands.add_parser(
        "access-token", help="Print the saved access token to stdout"
    )
    token_parser.add_argument(
        "--token-file", type=Path, default=DEFAULT_TOKEN_FILE
    )

    config_parser = commands.add_parser(
        "curl-config", help="Print a cURL config header for process substitution"
    )
    config_parser.add_argument(
        "--token-file", type=Path, default=DEFAULT_TOKEN_FILE
    )

    args = parser.parse_args()
    try:
        if args.command == "login":
            _login(args)
        elif args.command == "refresh":
            _refresh(args)
        else:
            tokens = _read_tokens(args.token_file)
            if args.command == "access-token":
                sys.stdout.write(tokens["accessToken"] + "\n")
            else:
                header = f'Authorization: Bearer {tokens["accessToken"]}'
                sys.stdout.write(f"header = {json.dumps(header)}\n")
    except (AuthError, OSError) as exc:
        sys.stderr.write(f"error: {exc}\n")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
