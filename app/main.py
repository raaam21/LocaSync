from fastapi import FastAPI

app = FastAPI(title="LocaSync")


@app.get("/healthz")
def healthz() -> dict[str, str]:
    return {"status": "ok"}
