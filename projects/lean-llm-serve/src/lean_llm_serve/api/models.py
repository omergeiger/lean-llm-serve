from starlette.requests import Request
from starlette.responses import JSONResponse

from .. import deps


async def list_models(request: Request) -> JSONResponse:
    deps.identity(request)
    settings = request.app.state.settings
    model = {
        "id": settings.model_name,
        "object": "model",
        "created": 0,
        "owned_by": "lean-llm-serve",
        "context_length": settings.model_context_tokens,  # FR-6
    }
    return JSONResponse({"object": "list", "data": [model]})
