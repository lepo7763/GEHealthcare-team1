from typing import List

from fastapi import APIRouter, File, Form, HTTPException, UploadFile

from app.diagnostics import packages as diagnostic_packages

from .privacy import scan_log_archive
from .schemas import AnalysisReport, PrivacyReport
from .service import analyze_log_archive, analyze_log_folder, InvalidLogArchiveError

router = APIRouter(prefix="/api/analysis", tags=["Log Analysis"])


@router.post("/packages/{package_id}", response_model=AnalysisReport)
def analyze_saved_log_package(package_id: str):
    package = diagnostic_packages.get(package_id)
    if package is None:
        raise HTTPException(
            status_code=404,
            detail="That package is no longer available. Run the collection again.",
        )
    try:
        with open(package.path, "rb") as archive:
            return analyze_log_archive(archive)
    except InvalidLogArchiveError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.post("/zip", response_model=AnalysisReport)
def analyze_log_zip(
    file: UploadFile = File(..., description="Diagnostic package zip from the Diagnostics page"),
):
    # Sync `def` (not `async def`) so FastAPI runs this in a worker thread;
    # unzipping and regex over big logs would otherwise block every other request.
    try:
        return analyze_log_archive(file.file)
    except InvalidLogArchiveError as e:
        # 400 rather than 500: the server is fine, the uploaded file is the problem
        raise HTTPException(status_code=400, detail=str(e))


@router.post("/folder", response_model=AnalysisReport)
def analyze_log_folder_upload(
    files: List[UploadFile] = File(..., description="Every file in the unzipped package"),
    paths: List[str] = Form(
        ..., description="Each file's path inside the picked folder, same order as files"
    ),
):
    # Paths come in a separate field because browsers and multipart parsers are not
    # consistent about keeping folders in the uploaded filename.
    if len(paths) != len(files):
        raise HTTPException(status_code=400, detail="Each uploaded file needs a matching path")
    try:
        return analyze_log_folder([(p, f.file, f.size or 0) for p, f in zip(paths, files)])
    except InvalidLogArchiveError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.post("/privacy", response_model=PrivacyReport)
def scan_log_zip_for_privacy(
    file: UploadFile = File(..., description="Zip from GET /api/logs/zip"),
):
    # Same upload and error handling as /zip; only the scan differs
    try:
        return scan_log_archive(file.file)
    except InvalidLogArchiveError as e:
        raise HTTPException(status_code=400, detail=str(e))
