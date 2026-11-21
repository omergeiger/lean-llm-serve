"""GET /admin/usage: per-key and awake-time usage for one UTC day, plus the month budget figures. Admin (P0) keys only."""

from starlette.requests import Request
from starlette.responses import JSONResponse

from .. import deps
from ..errors import ApiError
from ..wakes import parse_day


async def admin_usage(request: Request) -> JSONResponse:
    ident = deps.identity(request)
    if ident.tier != "P0":
        raise ApiError("forbidden", "admin keys only")
    st = request.app.state
    day = request.query_params.get("day")
    if day is not None:
        try:
            parse_day(day)
        except ValueError:
            raise ApiError("invalid_request", "day must be YYYY-MM-DD", param="day") from None
    return JSONResponse(
        {
            **st.ledger.report(day, st.settings.p1_awake_allowance_min_per_day * 60),
            "budget": st.budget.snapshot().as_dict(),
            "alerts": st.alerts.status(),
        }
    )
