"""The web server: the Streamlit page and ``/healthz``, in one process.

The index is loaded before the port is opened, so a server that answers has one.
"""

from pathlib import Path
from urllib.parse import urlsplit

import uvicorn
from starlette.datastructures import MutableHeaders
from starlette.middleware import Middleware
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Route
from starlette.types import ASGIApp, Message, Receive, Scope, Send
from streamlit.starlette import App
from streamlit.web.bootstrap import load_config_options

from regcite.page import Service, current, use

# Nothing is sent home, no source file is watched, no developer tools are offered, and a visitor
# sees no traceback. Streamlit reads its STREAMLIT_* variables only under its own command, so
# these are given to it directly, over whatever a config.toml says.
SETTINGS = {
    "browser.gatherUsageStats": False,
    "server.headless": True,
    "server.fileWatcherType": "none",
    "server.showEmailPrompt": False,
    "server.enableStaticServing": False,
    "client.toolbarMode": "minimal",
    "client.showErrorDetails": "none",
}
# The browser itself refuses to send anything elsewhere, whatever the page's scripts try.
POLICY = "connect-src 'self'; form-action 'self'; frame-ancestors 'self'; object-src 'none'"
SCRIPT = Path(__file__).with_name("page_app.py")


async def healthz(_request: Request) -> JSONResponse:
    service = current()
    if service is None or not service.chunks:
        return JSONResponse({"status": "index not loaded"}, status_code=503)
    return JSONResponse(
        {"status": "ok", "acts": sorted(service.acts), "passages": len(service.chunks)}
    )


class Local:
    """Keep the page to itself: a policy on every response, and no WebSocket from another site.

    Streamlit would refuse such a WebSocket too, but only after asking an outside service for this
    machine's address; this server makes no network call.
    """

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "websocket":
            headers = {name: value.decode("latin-1") for name, value in scope["headers"]}
            origin = headers.get(b"origin")
            if origin is not None and urlsplit(origin).netloc != headers.get(b"host"):
                await send({"type": "websocket.close", "code": 1008})
                return

        async def with_policy(message: Message) -> None:
            if message["type"] == "http.response.start":
                MutableHeaders(scope=message)["Content-Security-Policy"] = POLICY
            await send(message)

        await self.app(scope, receive, with_policy)


def web_app() -> App:
    load_config_options(dict(SETTINGS))
    return App(
        SCRIPT,
        routes=[Route("/healthz", healthz)],
        middleware=[Middleware(Local)],
    )


def run(service: Service, host: str, port: int) -> None:
    use(service)
    uvicorn.run(web_app(), host=host, port=port, access_log=False)
