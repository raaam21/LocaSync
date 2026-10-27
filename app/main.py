from fastapi import Depends, FastAPI

from app.api import export, jobs, projects
from app.api.deps import require_api_key
from app.web import views

app = FastAPI(title="LocaSync")
for router in (projects.router, jobs.router, export.router):
    app.include_router(router, dependencies=[Depends(require_api_key)])
app.include_router(views.router)


@app.get("/healthz")
def healthz() -> dict[str, str]:
    return {"status": "ok"}
