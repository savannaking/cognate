"""Who may call this API: tree-app and programs on this computer, but no web page.

There is no login, and a web page open in someone's browser can send requests to addresses on
their own computer. So a request is refused when

- it is addressed to a name that isn't this computer's. A website can point its own name at
  127.0.0.1 (DNS rebinding), and its pages then count as the same site as this API.
- a browser says that a page from somewhere else sent it (Origin, Sec-Fetch-Site).
- DNA_API_SECRET is set and the request doesn't have it. The desktop app makes one up at each
  start, so that other programs and other people's accounts on the computer can't call this either.
"""
import hmac
from urllib.parse import urlsplit

THIS_COMPUTER = frozenset({"localhost", "127.0.0.1", "::1"})
SECRET_HEADER = "x-cognate-secret"


def _hostname(address: str) -> str | None:
    try:
        return urlsplit(address).hostname
    except ValueError:
        return None


def refusal(headers: dict[str, str], hosts: frozenset[str], secret: str | None = None) -> str | None:
    """Why a request with these headers (names in lower case) is refused; None if it isn't."""
    host = headers.get("host", "")
    if _hostname("//" + host) not in hosts:
        return "This API only answers to this computer's own name."
    origin = headers.get("origin")
    if (origin is not None and origin != f"http://{host}") \
            or headers.get("sec-fetch-site", "none") not in ("none", "same-origin"):
        return "This API doesn't answer other web pages."
    if secret and not hmac.compare_digest(headers.get(SECRET_HEADER, "").encode(), secret.encode()):
        return "This API only answers the app that started it."
    return None


class Guard:
    """ASGI middleware. `refuse` makes the response from the reason."""

    def __init__(self, app, hosts: frozenset[str], secret: str | None, refuse):
        self.app, self.hosts, self.secret, self.refuse = app, hosts, secret, refuse

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http":
            headers = {k.decode("latin-1").lower(): v.decode("latin-1") for k, v in scope["headers"]}
            why = refusal(headers, self.hosts, self.secret)
            if why:
                return await self.refuse(why)(scope, receive, send)
        return await self.app(scope, receive, send)
