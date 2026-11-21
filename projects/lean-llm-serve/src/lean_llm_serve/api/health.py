from starlette.requests import Request
from starlette.responses import JSONResponse


async def healthz(request: Request) -> JSONResponse:
    return JSONResponse({"status": "ok"})


async def readyz(request: Request) -> JSONResponse:
    """Gateway is up; `engine` is asleep | waking | ready | draining; `budget_warn` once the warn stage is reached
    (a boolean only, no figures: S6). Probes never wake or touch the host."""
    st = request.app.state
    return JSONResponse({"status": "ok", "engine": st.host.state, "budget_warn": st.budget.snapshot().stage > 0})
