from starlette.requests import Request
from starlette.responses import JSONResponse


async def healthz(request: Request) -> JSONResponse:
    return JSONResponse({"status": "ok"})


async def readyz(request: Request) -> JSONResponse:
    """Gateway is up; `engine` is asleep | waking | ready | draining. Probes never wake or touch the host."""
    return JSONResponse({"status": "ok", "engine": request.app.state.host.state})
