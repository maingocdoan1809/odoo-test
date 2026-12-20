from ipaddress import ip_address
from pathlib import Path

from fastapi import HTTPException
from starlette.middleware.trustedhost import TrustedHostMiddleware
from starlette.responses import FileResponse, JSONResponse


def protect_local(app):
    @app.middleware("http")
    async def protect(request, call_next):
        host = request.headers.get("host", "")
        client = request.client.host if request.client else ""
        testing = client == "testclient" and host == "testserver"
        try:
            local = ip_address(client).is_loopback
        except ValueError:
            local = False
        origin = request.headers.get("origin")
        fetch_site = request.headers.get("sec-fetch-site")
        mutation = request.method not in {"GET", "HEAD", "OPTIONS"}
        same_origin = origin == f"{request.url.scheme}://{host}"
        if (not (local or testing) or (host == "testserver" and not testing) or
                (request.url.path.startswith("/api/") and (
                    (origin is not None and not same_origin) or
                    fetch_site == "cross-site" or (mutation and fetch_site is not None and not same_origin)))):
            return JSONResponse({"code": "LOCAL_ORIGIN_REQUIRED", "message": "Only the local Studio origin can use this API",
                                 "details": None, "requestId": "local-policy"}, status_code=403)
        response = await call_next(request)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("Referrer-Policy", "no-referrer")
        return response

    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["localhost", "127.0.0.1", "testserver"])


def serve_web(app, dist: Path):
    dist = dist.resolve()

    @app.get("/{path:path}", include_in_schema=False)
    async def frontend(path: str):
        if path == "api" or path.startswith("api/"):
            raise HTTPException(404)
        candidate = (dist / path).resolve()
        if not candidate.is_relative_to(dist):
            raise HTTPException(404)
        if candidate.is_file():
            return FileResponse(candidate)
        index = dist / "index.html"
        if Path(path).suffix or not index.is_file():
            raise HTTPException(404)
        return FileResponse(index)
