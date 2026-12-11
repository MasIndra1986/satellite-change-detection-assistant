from pathlib import Path
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from .models import AskRequest, SiteCreate
from . import service
from .outputs import write_outputs, write_png_chip

app = FastAPI(title="Satellite Change Detection Assistant", version="0.2.0")
STATIC = Path(__file__).resolve().parent.parent / "static"


@app.get("/health")
def health():
    return {"status": "ok"}


@app.post("/sites", status_code=201)
def create_site(req: SiteCreate):
    record = service.create_site(req)
    return {"site_id": record["site_id"], "indicators": record["indicators"],
            "needs_review": record["evidence"]["needs_review"]}


@app.get("/sites/{site_id}/indicators")
def get_indicators(site_id: str):
    record = service.get_site(site_id)
    if record is None:
        raise HTTPException(404, "site not found; create it via POST /sites first")
    return {"site_id": site_id, "indicators": record["indicators"]}


@app.get("/sites/{site_id}/evidence")
def get_evidence(site_id: str):
    record = service.get_site(site_id)
    if record is None:
        raise HTTPException(404, "site not found; create it via POST /sites first")
    return record["evidence"]


@app.get("/sites/{site_id}/outputs")
def get_outputs(site_id: str):
    record = service.get_site(site_id)
    if record is None:
        raise HTTPException(404, "site not found; create it via POST /sites first")
    outdir = Path(__file__).resolve().parent.parent / "outputs" / site_id
    return {"site_id": site_id, "outputs": write_outputs(record, outdir)}


@app.get("/sites/{site_id}/chip")
def get_chip(site_id: str):
    record = service.get_site(site_id)
    if record is None:
        raise HTTPException(404, "site not found; create it via POST /sites first")
    outdir = Path(__file__).resolve().parent.parent / "outputs" / site_id
    outdir.mkdir(parents=True, exist_ok=True)
    path = outdir / "before_after.png"
    write_png_chip(record["arrays"]["bands_before"],
                   record["arrays"]["bands_after"], path,
                   record["arrays"].get("water_before"),
                   record["arrays"].get("water_after"))
    return FileResponse(path, media_type="image/png")


@app.post("/ask")
def ask(req: AskRequest):
    record = service.get_site(req.site_id) if req.site_id and req.location is None else None
    if record is None:
        record = service.create_site(req)
    result = service.answer_question(record, req.question, req.language)
    return {"site_id": record["site_id"], **result}


@app.get("/")
def viewer():
    return FileResponse(STATIC / "index.html")
