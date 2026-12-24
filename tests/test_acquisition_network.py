"""Defensive checks for the fixed public GitHub acquisition destinations."""

import ipaddress
import socket
from pathlib import Path

import pytest

from repomentor.core.errors import AnalysisError
from repomentor.repositories.git import Git
from repomentor.repositories.network import public_addresses


@pytest.mark.parametrize(
    "address", ["127.0.0.1", "169.254.169.254", "192.168.0.1", "::1", "224.0.0.1"]
)
def test_non_public_dns_results_are_rejected(address: str, monkeypatch) -> None:
    monkeypatch.setattr(socket, "getaddrinfo", lambda *_a, **_k: [(0, 0, 0, "", (address, 443))])
    with pytest.raises(AnalysisError, match="public network"):
        public_addresses("github.com")


def test_git_pins_checked_dns_and_removes_proxy_credentials(tmp_path: Path, monkeypatch) -> None:
    address = ipaddress.ip_address("140.82.112.4")
    monkeypatch.setenv("HTTPS_PROXY", "http://127.0.0.1:8888")
    monkeypatch.setenv("GIT_SSL_NO_VERIFY", "1")
    monkeypatch.setattr(
        socket, "getaddrinfo", lambda *_a, **_k: [(0, 0, 0, "", (str(address), 443))]
    )
    git = Git(tmp_path, 5)
    command, env = git.command(
        ("ls-remote", "--", "https://github.com/example/example.git", "HEAD")
    )
    assert f"http.curloptResolve=github.com:443:{address}" in command
    assert "http.followRedirects=false" in command and "http.sslVerify=true" in command
    assert "HTTPS_PROXY" not in env and "GIT_SSL_NO_VERIFY" not in env
