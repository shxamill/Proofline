"""The backend. It validates requests, starts investigations and returns results.

It has no login, so it only answers this computer. Two extra checks stop a website open in
your browser from using it behind your back: requests must be addressed to localhost, and
must not come from another site's page.
"""

import sqlite3
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
from dataclasses import asdict
from typing import Annotated

from dotenv import load_dotenv
from fastapi import Depends, FastAPI, HTTPException, Request, Response, UploadFile
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from starlette.middleware.trustedhost import TrustedHostMiddleware

from agents.orchestrator import run_investigation
from agents.runtime import missing_key_message, model_name
from database import investigations as store
from database.database import (
    Source,
    connect,
    create_workspace,
    delete_source,
    delete_workspace,
    get_section_text,
    get_source,
    list_section_names,
    list_sources,
    list_workspaces,
    workspace_exists,
)
from evaluations.reports import load_reports
from ingestion.document import SourceError
from ingestion.github_reader import read_github
from ingestion.pdf_reader import MAX_FILE_BYTES, read_pdf
from ingestion.web_reader import read_web
from retrieval.indexer import DuplicateSourceError, index_document
from retrieval.search import search
from verification.citation_checker import (
    Citation,
    CitationStatus,
    check_citation,
    sections_containing,
)

HOSTS = ["127.0.0.1", "localhost"]
MAX_BODY_BYTES = MAX_FILE_BYTES + 1024 * 1024  # room for the upload's own packaging

load_dotenv()


@asynccontextmanager
async def lifespan(app: FastAPI):
    with connect() as connection:
        store.fail_unfinished(connection)
    # One at a time: free model quotas are too small for parallel investigations.
    app.state.worker = ThreadPoolExecutor(max_workers=1)
    yield
    app.state.worker.shutdown(wait=False, cancel_futures=True)


app = FastAPI(title="Proofline", lifespan=lifespan)
app.add_middleware(TrustedHostMiddleware, allowed_hosts=HOSTS)


@app.middleware("http")
async def protect(request: Request, call_next):
    origin = request.headers.get("origin")
    if origin and origin != f"{request.url.scheme}://{request.url.netloc}":
        return JSONResponse({"detail": "Requests from other websites are not allowed."}, 403)
    if request.method == "POST":
        length = request.headers.get("content-length", "")
        if not length.isdigit():
            return JSONResponse({"detail": "The size of the request is missing."}, 411)
        if int(length) > MAX_BODY_BYTES:
            return JSONResponse({"detail": "The file is too large."}, 413)
    return await call_next(request)


@app.exception_handler(SourceError)
@app.exception_handler(DuplicateSourceError)
async def explain(request: Request, error: ValueError):
    status = 409 if isinstance(error, DuplicateSourceError) else 422
    return JSONResponse({"detail": str(error)}, status)


def database() -> Iterator[sqlite3.Connection]:
    with connect() as connection:
        yield connection


Database = Annotated[sqlite3.Connection, Depends(database, scope="function")]


def existing_workspace(workspace_id: int, connection: Database) -> int:
    if not workspace_exists(connection, workspace_id):
        raise HTTPException(404, "This workspace does not exist.")
    return workspace_id


WorkspaceId = Annotated[int, Depends(existing_workspace)]


def existing_source(workspace_id: WorkspaceId, source_id: int, connection: Database) -> Source:
    source = get_source(connection, workspace_id, source_id)
    if source is None:
        raise HTTPException(404, "This source does not exist.")
    return source


ExistingSource = Annotated[Source, Depends(existing_source)]


class NewWorkspace(BaseModel):
    name: str = Field(max_length=100)


class Address(BaseModel):
    url: str = Field(max_length=2000)


class Question(BaseModel):
    question: str = Field(min_length=3, max_length=1000)


class CitationRequest(BaseModel):
    source_id: int
    section: str
    quote: str = Field(max_length=20_000)


@app.get("/status")
def status() -> dict:
    return {"model": model_name(), "setup_needed": missing_key_message()}


@app.get("/evaluations")
def evaluations() -> list[dict]:
    return load_reports()


@app.get("/workspaces")
def workspaces(connection: Database) -> list[dict]:
    return [asdict(workspace) for workspace in list_workspaces(connection)]


@app.post("/workspaces", status_code=201)
def add_workspace(body: NewWorkspace, connection: Database) -> dict:
    try:
        return asdict(create_workspace(connection, body.name))
    except ValueError as error:
        raise HTTPException(422, str(error)) from error


@app.delete("/workspaces/{workspace_id}", status_code=204)
def remove_workspace(workspace_id: WorkspaceId, connection: Database) -> Response:
    delete_workspace(connection, workspace_id)
    return Response(status_code=204)


@app.get("/workspaces/{workspace_id}/sources")
def sources(workspace_id: WorkspaceId, connection: Database) -> list[dict]:
    return [asdict(source) for source in list_sources(connection, workspace_id)]


# These are ordinary functions, not async ones, so FastAPI runs them in a thread and a slow
# download or a large PDF does not hold up everything else.
@app.post("/workspaces/{workspace_id}/sources/pdf", status_code=201)
def add_pdf(workspace_id: WorkspaceId, file: UploadFile, connection: Database) -> dict:
    document = read_pdf(file.filename or "", file.file.read(MAX_FILE_BYTES + 1))
    return asdict(index_document(connection, workspace_id, document))


@app.post("/workspaces/{workspace_id}/sources/github", status_code=201)
def add_github(workspace_id: WorkspaceId, body: Address, connection: Database) -> dict:
    return asdict(index_document(connection, workspace_id, read_github(body.url)))


@app.post("/workspaces/{workspace_id}/sources/web", status_code=201)
def add_web(workspace_id: WorkspaceId, body: Address, connection: Database) -> dict:
    return asdict(index_document(connection, workspace_id, read_web(body.url)))


@app.delete("/workspaces/{workspace_id}/sources/{source_id}", status_code=204)
def remove_source(source: ExistingSource, connection: Database) -> Response:
    delete_source(connection, source.workspace_id, source.id)
    return Response(status_code=204)


@app.get("/workspaces/{workspace_id}/sources/{source_id}/sections")
def section_names(source: ExistingSource, connection: Database) -> list[str]:
    return list_section_names(connection, source.id)


@app.get("/workspaces/{workspace_id}/sources/{source_id}/section")
def section(source: ExistingSource, name: str, connection: Database) -> dict:
    text = get_section_text(connection, source.id, name)
    if text is None:
        raise HTTPException(404, "This page or file does not exist.")
    return {"name": name, "text": text}


@app.get("/workspaces/{workspace_id}/search")
def find(workspace_id: WorkspaceId, q: str, connection: Database) -> dict:
    return asdict(search(connection, workspace_id, q[:1000]))


@app.post("/workspaces/{workspace_id}/citations/check")
def check(workspace_id: WorkspaceId, body: CitationRequest, connection: Database) -> dict:
    source = existing_source(workspace_id, body.source_id, connection)
    citation = Citation(source.id, source.version, body.section, body.quote)
    result = check_citation(connection, workspace_id, citation)
    elsewhere = []
    if result.status is CitationStatus.QUOTE_NOT_FOUND:
        elsewhere = sections_containing(connection, source.id, body.quote)
    return {**asdict(result), "passed": result.passed, "found_in": elsewhere}


@app.get("/workspaces/{workspace_id}/investigations")
def investigations(workspace_id: WorkspaceId, connection: Database) -> list[dict]:
    return store.list_investigations(connection, workspace_id)


@app.post("/workspaces/{workspace_id}/investigations", status_code=202)
def start_investigation(
    workspace_id: WorkspaceId, body: Question, request: Request, connection: Database
) -> dict:
    if message := missing_key_message():
        raise HTTPException(409, message)
    if not list_sources(connection, workspace_id):
        raise HTTPException(409, "Add a source first. Proofline only answers from your sources.")
    investigation_id = store.create_investigation(connection, workspace_id, body.question.strip())
    request.app.state.worker.submit(run_investigation, investigation_id)
    return {"id": investigation_id}


@app.get("/workspaces/{workspace_id}/investigations/{investigation_id}")
def investigation(workspace_id: WorkspaceId, investigation_id: int, connection: Database) -> dict:
    report = store.load_report(connection, workspace_id, investigation_id)
    if report is None:
        raise HTTPException(404, "This investigation does not exist.")
    return report


@app.delete("/workspaces/{workspace_id}/investigations/{investigation_id}", status_code=204)
def remove_investigation(
    workspace_id: WorkspaceId, investigation_id: int, connection: Database
) -> Response:
    report = investigation(workspace_id, investigation_id, connection)
    if report["status"] in {"queued", "running"}:
        raise HTTPException(409, "Wait until the investigation has finished.")
    store.delete_investigation(connection, workspace_id, investigation_id)
    return Response(status_code=204)
