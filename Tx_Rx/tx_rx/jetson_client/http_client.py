"""HTTP client helpers for direct Jetson-to-WSL communication."""

from __future__ import annotations

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry


def direct_session(max_retries: int = 3) -> requests.Session:
    """Create a session that does not route private WSL traffic through env proxies."""

    session = requests.Session()
    session.trust_env = False
    retry_options = dict(
        total=max(0, int(max_retries)),
        connect=max(0, int(max_retries)),
        read=max(0, int(max_retries)),
        status=max(0, int(max_retries)),
        backoff_factor=0.3,
        status_forcelist=(429, 502, 503, 504),
        raise_on_status=False,
    )
    try:
        retry = Retry(
            allowed_methods=frozenset({"GET", "HEAD"}),
            **retry_options,
        )
    except TypeError:  # urllib3 < 1.26 on JetPack 5
        retry = Retry(
            method_whitelist=frozenset({"GET", "HEAD"}),
            **retry_options,
        )
    adapter = HTTPAdapter(max_retries=retry)
    session.mount("http://", adapter)
    session.mount("https://", adapter)
    return session


def network_timeout(seconds: float, read_cap: float = None):
    """Return a short connect timeout plus the configured read budget."""

    configured = max(0.1, float(seconds))
    read_timeout = (
        configured
        if read_cap is None
        else min(configured, max(0.1, float(read_cap)))
    )
    return min(2.0, configured), read_timeout


def definitely_not_sent(error: BaseException) -> bool:
    """Only connection-establishment failures prove a POST never reached RX."""

    from urllib3.exceptions import NewConnectionError

    pending = [error]
    visited = set()
    while pending:
        item = pending.pop()
        if id(item) in visited:
            continue
        visited.add(id(item))
        if isinstance(item, (requests.ConnectTimeout, NewConnectionError)):
            return True
        pending.extend(value for value in (
            getattr(item, "reason", None), getattr(item, "__cause__", None),
            *getattr(item, "args", ()),
        ) if isinstance(value, BaseException))
    return False


def endpoint_session(config, session=None):
    """Pin every request to the task's explicitly selected HTTP endpoint."""

    if isinstance(session, _EndpointSession):
        if session.config == config:
            return session
        session = session.client
    return _EndpointSession(config, session)


class _EndpointSession:
    def __init__(self, config, session=None):
        self.config = config
        self.client = session or direct_session(max_retries=0)
        self.last_server_url = config.selected_server_url
        self.last_post_uncertain = False

    def get(self, url, **kwargs):
        return self._request("get", url, kwargs)

    def post(self, url, **kwargs):
        # Redirects can replay a POST before delivery can be classified.
        kwargs.setdefault("allow_redirects", False)
        return self._request("post", url, kwargs)

    def _request(self, method, url, kwargs):
        prefix = self.config.server_url
        if not url.startswith(prefix + "/"):
            raise ValueError("request URL is outside the configured RX service")
        suffix = url[len(prefix):]
        if method == "post":
            self.last_post_uncertain = False
        try:
            response = getattr(self.client, method)(self.last_server_url + suffix, **kwargs)
        except (requests.ConnectionError, requests.Timeout) as exc:
            if method == "post":
                self.last_post_uncertain = not definitely_not_sent(exc)
            raise
        if method == "post":
            self.last_post_uncertain = True
        if method == "get" and suffix == self.config.health_path:
            try:
                payload = response.json()
                healthy = (getattr(response, "status_code", 200) == 200
                           and isinstance(payload, dict) and payload.get("status") == "ok")
            except (ValueError, TypeError):
                healthy = False
            if not healthy:
                raise requests.HTTPError("RX service probe did not return HTTP 200 with status=ok", response=response)
        return response

    def close(self):
        self.client.close()
