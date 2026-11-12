from collections.abc import Mapping
from ipaddress import ip_address
from typing import Any
from urllib.parse import urlsplit

import requests


def _is_loopback(host: str) -> bool:
    if host == "localhost":
        return True
    try:
        return ip_address(host).is_loopback
    except ValueError:
        return False


def request_api(
    method: str, api_url: str, path: str, body: dict[str, Any] | None = None,
    *, token: str = "", params: Mapping[str, str] | None = None,
) -> requests.Response:
    target = urlsplit(api_url)
    if not target.hostname or target.username is not None or target.password is not None or target.query or target.fragment:
        raise ValueError("API URL must contain a host and no credentials, query or fragment")
    if target.scheme != "https" and not (target.scheme == "http" and _is_loopback(target.hostname)):
        raise ValueError("API URL must use HTTPS except for loopback development")
    if not path.startswith("/") or path.startswith("//") or "\\" in path or urlsplit(path).fragment:
        raise ValueError("API path must be an absolute path within the configured API")
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    response = requests.request(
        method, f"{api_url.rstrip('/')}{path}", json=body, params=params,
        headers=headers, timeout=30, allow_redirects=False,
    )
    if 300 <= response.status_code < 400:
        raise requests.HTTPError("API redirects are not permitted", response=response)
    response.raise_for_status()
    return response