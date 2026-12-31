"""Server lokal ANDAL Web."""
import re
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, File, Form, Request, UploadFile
from fastapi.responses import JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from starlette.middleware.trustedhost import TrustedHostMiddleware

from . import config as cfg
from . import demo, evaluation, figures, llm, review, runs, sent
from .hoq import history as hoq_history
from .hoq import pipeline as hoq_pipeline
from .hoq import products as hoq_products
from .hoq import review as hoq_review
from .hoq import web as hoq_web


@asynccontextmanager
async def lifespan(_):
    runs.recover()
    runs.sync_history()
    hoq_history.sync()
    hoq_review.sync()
    hoq_products.upgrade()
    hoq_pipeline.recover()
    yield


app = FastAPI(title="ANDAL Web", lifespan=lifespan)
app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost"])


@app.middleware("http")
async def only_from_this_page(request: Request, call_next):
    """Situs lain di browser yang sama tidak bisa memicu run berbayar: header khusus ini hanya dapat dikirim halaman ANDAL Web."""
    if request.method != "GET" and request.headers.get("x-andal") != "1":
        return JSONResponse({"detail": "Permintaan ditolak."}, status_code=403)
    return await call_next(request)


@app.exception_handler(runs.UserError)
async def user_error(_, e):
    return JSONResponse({"detail": str(e)}, status_code=400)


class StartOptions(BaseModel):
    approved_pairs: int | None = None
    exclude_failed: bool = False


class ModelChoice(BaseModel):
    ekstraksi: str
    polaritas: str
    relasi: str


class PairingChoice(BaseModel):
    pairing: str


@app.get("/api/status")
def status():
    key, source = cfg.key_info()
    return {"key_set": bool(key), "key_source": source, "defaults": cfg.DEFAULTS, "embedding": {k: cfg.EMBEDDING[k] for k in ("name", "top_k", "threshold")},
            "models": {k: {f: m[f] for f in ("name", "model", "tag", "notes", "cost")} for k, m in cfg.CATALOG.items()}}


class KeyInput(BaseModel):
    key: str = ""
    remember: bool = False


@app.post("/api/key")
def set_key(body: KeyInput):
    """Key kosong = lupakan key yang diisi lewat web. Key tidak pernah dikirim balik."""
    key = body.key.strip()
    if key and not re.fullmatch(r"[A-Za-z0-9_-]{20,200}", key):
        raise runs.UserError("API key ini tidak berbentuk key OpenRouter. Salin ulang seluruhnya, biasanya diawali sk-or-.")
    cfg.set_key(key, body.remember)
    return status()


@app.post("/api/test-connection")
def test_connection():
    return llm.test_connection()


@app.post("/api/preview")
def preview(file: UploadFile = File()):
    return runs.preview(file.filename or "", file.file.read())


@app.get("/api/runs")
def list_runs():
    return runs.list_runs()


def cleaning_options(text_column: str = Form(), id_column: str = Form(""), follow_up_column: str = Form(""), days_column: str = Form(""),
                     strip_template: bool = Form(True), extra_labels: str = Form("")):
    return {"text_column": text_column, "id_column": id_column, "follow_up_column": follow_up_column, "days_column": days_column,
            "strip_template": strip_template, "extra_labels": extra_labels}


@app.post("/api/clean-preview")
def clean_preview(file: UploadFile = File(), options: dict = Depends(cleaning_options)):
    return runs.clean_file(file.filename or "", file.file.read(), options)[1]


@app.post("/api/runs")
def create(file: UploadFile = File(), product: str = Form(), note: str = Form(""), options: dict = Depends(cleaning_options)):
    return runs.create(file.filename or "", file.file.read(), product, options, note)


@app.post("/api/import")
def import_run(file: UploadFile = File()):
    return runs.import_zip(file.file.read())


@app.get("/api/runs/{run_id}")
def get(run_id: str):
    return runs.get(run_id)


@app.post("/api/runs/{run_id}/models")
def choose_models(run_id: str, choice: ModelChoice):
    return runs.choose_models(run_id, choice.model_dump())


@app.post("/api/runs/{run_id}/pairing")
def choose_pairing(run_id: str, choice: PairingChoice):
    return runs.choose_pairing(run_id, choice.pairing)


class Mark(BaseModel):
    key: str
    mark: dict | None = None


class Added(BaseModel):
    review_id: str
    items: list[dict]


@app.get("/api/runs/{run_id}/review")
def get_review(run_id: str):
    return review.view(run_id)


@app.post("/api/runs/{run_id}/review/mark")
def mark_review(run_id: str, body: Mark):
    return review.set_mark(run_id, body.key, body.mark)


@app.post("/api/runs/{run_id}/review/added")
def add_to_review(run_id: str, body: Added):
    return review.set_added(run_id, body.review_id, body.items)


class Finished(BaseModel):
    review_id: str
    value: bool


@app.post("/api/runs/{run_id}/review/finished")
def finish_review(run_id: str, body: Finished):
    return review.set_finished(run_id, body.review_id, body.value)


@app.get("/api/runs/{run_id}/prompts")
def prompts(run_id: str):
    return sent.view(run_id)


@app.get("/api/runs/{run_id}/prompts-text")
def prompts_text(run_id: str):
    return download(sent.text(run_id), f"prompt_{run_id}.txt", "text/plain; charset=utf-8")


@app.get("/api/runs/{run_id}/evaluation")
def get_evaluation(run_id: str):
    return evaluation.summary(run_id)


@app.get("/api/runs/{run_id}/evaluation-excel")
def evaluation_excel(run_id: str):
    return download(evaluation.excel(run_id), f"Evaluasi_Peneliti_{run_id}.xlsx", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")


@app.post("/api/runs/{run_id}/corrected")
def create_corrected(run_id: str):
    return review.create_corrected(run_id)


@app.get("/api/runs/{run_id}/origin")
def origin(run_id: str):
    """Kandidat HoQ run asal, untuk dibandingkan dengan versi terkoreksi."""
    return review.origin_priority(run_id)


@app.get("/api/runs/{run_id}/stage/{stage}")
def stage(run_id: str, stage: str):
    return runs.stage_rows(run_id, stage)


@app.get("/api/runs/{run_id}/stage/{stage}/csv")
def stage_csv(run_id: str, stage: str):
    return download(runs.stage_csv(run_id, stage), f"{stage}_{run_id}.csv", "text/csv")


@app.post("/api/runs/{run_id}/start")
def start(run_id: str, options: StartOptions):
    return runs.start(run_id, options.approved_pairs, options.exclude_failed)


@app.post("/api/runs/{run_id}/cancel")
def cancel(run_id: str):
    return runs.cancel(run_id)


@app.get("/api/runs/{run_id}/results")
def results(run_id: str):
    return runs.results(run_id)


def download(data, name, kind):
    return Response(data, media_type=kind, headers={"Content-Disposition": f'attachment; filename="{name}"'})


@app.get("/api/runs/{run_id}/excel")
def excel(run_id: str):
    return download(runs.excel_bytes(run_id), f"ANDAL_Hasil_Lengkap_{run_id}.xlsx", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")


@app.get("/api/runs/{run_id}/csv")
def csv_files(run_id: str):
    return download(runs.csv_zip(run_id), f"CSV_ANDAL_{run_id}.zip", "application/zip")


@app.get("/api/runs/{run_id}/demo")
def demo_site(run_id: str):
    return download(demo.build(run_id), f"demo_ANDAL_{run_id}.zip", "application/zip")


@app.get("/api/runs/{run_id}/figure/{name}.{kind}")
def figure(run_id: str, name: str, kind: str):
    data = runs.figure(run_id, name, kind)
    return download(data, f"{(figures.NAMES | evaluation.FIGURES)[name]}_{run_id}.{kind}", "image/png" if kind == "png" else "image/svg+xml")


@app.get("/api/runs/{run_id}/all")
def everything(run_id: str):
    return download(runs.everything(run_id), f"ANDAL_{run_id}.zip", "application/zip")


@app.get("/api/runs/{run_id}/export")
def export(run_id: str):
    return download(runs.export_zip(run_id), f"run_{run_id}.zip", "application/zip")


app.include_router(hoq_web.router)

if cfg.DIST.is_dir():
    app.mount("/", StaticFiles(directory=cfg.DIST, html=True))
