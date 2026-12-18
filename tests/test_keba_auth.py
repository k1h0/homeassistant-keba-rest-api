"""Tests for the standalone KEBA API authentication helper."""

import importlib.util
import json
import os
import stat
import sys
from pathlib import Path
from typing import Self
from unittest.mock import Mock

import pytest

AUTH_SCRIPT = (
    Path(__file__).parents[1] / "docs" / "keba-rest-api" / "auth.py"
)
SPEC = importlib.util.spec_from_file_location("keba_auth", AUTH_SCRIPT)
assert SPEC is not None
assert SPEC.loader is not None
auth = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(auth)


class FakeResponse:
    """Context manager exposing a JSON API response."""

    def __init__(self, value: dict[str, str]) -> None:
        """Create a JSON response from a mapping."""
        self.payload = json.dumps(value).encode()

    def __enter__(self) -> Self:
        """Return this response as a context manager."""
        return self

    def __exit__(self, *_args: object) -> bool:
        """Close the context manager."""
        return False

    def read(self) -> bytes:
        """Return the response body."""
        return self.payload


def test_login_posts_credentials_and_saves_tokens(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Login follows the v2 JSON contract and saves only private token data."""
    token_file = tmp_path / "private" / "tokens.json"
    response = FakeResponse({"accessToken": "access", "refreshToken": "refresh"})
    request_mock = Mock(return_value=response)
    monkeypatch.setattr(auth, "urlopen", request_mock)
    monkeypatch.setattr("builtins.input", lambda _prompt: "wallbox-user")
    monkeypatch.setattr(auth.getpass, "getpass", lambda _prompt: "wallbox-password")
    monkeypatch.setattr(
        sys,
        "argv",
        [
            str(AUTH_SCRIPT),
            "login",
            "--url",
            "https://wallbox.example:8443",
            "--token-file",
            str(token_file),
        ],
    )

    assert auth.main() == 0

    request = request_mock.call_args.args[0]
    assert request.full_url == "https://wallbox.example:8443/v2/jwt/login"
    assert request.get_method() == "POST"
    assert request.get_header("Content-type") == "application/json"
    assert json.loads(request.data) == {
        "username": "wallbox-user",
        "password": "wallbox-password",
    }
    assert json.loads(token_file.read_text()) == {
        "url": "https://wallbox.example:8443",
        "accessToken": "access",
        "refreshToken": "refresh",
    }
    if os.name == "posix":
        assert stat.S_IMODE(token_file.stat().st_mode) == 0o600
        assert stat.S_IMODE(token_file.parent.stat().st_mode) == 0o700
    assert "wallbox-password" not in capsys.readouterr().out


def test_refresh_uses_refresh_bearer_and_keeps_refresh_token(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Refresh authenticates with the stored refresh token and persists access."""
    token_file = tmp_path / "private" / "tokens.json"
    auth._write_tokens(
        token_file,
        {
            "url": "https://wallbox.example:8443",
            "accessToken": "old-access",
            "refreshToken": "refresh",
        },
    )
    request_mock = Mock(
        return_value=FakeResponse(
            {"accessToken": "new-access", "refreshToken": "new-refresh"}
        )
    )
    monkeypatch.setattr(auth, "urlopen", request_mock)
    monkeypatch.setattr(
        sys,
        "argv",
        [str(AUTH_SCRIPT), "refresh", "--token-file", str(token_file)],
    )

    assert auth.main() == 0

    request = request_mock.call_args.args[0]
    assert request.full_url == "https://wallbox.example:8443/v2/jwt/refresh"
    assert request.get_method() == "POST"
    assert request.data is None
    assert request.get_header("Authorization") == "Bearer refresh"
    saved = json.loads(token_file.read_text())
    assert saved["accessToken"] == "new-access"
    assert saved["refreshToken"] == "new-refresh"
