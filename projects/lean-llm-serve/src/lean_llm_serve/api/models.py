from starlette.requests import Request
from starlette.responses import JSONResponse

from .. import deps


async def list_models(request: Request) -> JSONResponse:
    deps.identity(request)
    name = request.app.state.settings.model_name
    return JSONResponse(
        {"object": "list", "data": [{"id": name, "object": "model", "created": 0, "owned_by": "lean-llm-serve"}]}
    )
