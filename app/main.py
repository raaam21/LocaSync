from fastapi import Depends, FastAPI

from app.api import projects
from app.api.deps import require_api_key

app = FastAPI(title="LocaSync")
app.include_router(projects.router, dependencies=[Depends(require_api_key)])


@app.get("/healthz")
def healthz() -> dict[str, str]:
    return {"status": "ok"}
