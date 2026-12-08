"""UMF RTI capture results (umf_rti/) from an uploaded package."""

import sqlite3
import zipfile
from typing import List, Optional

from app.umf_rti.analysis import DISCOVERY_XML_PATH, summarize_files

from ..schemas import UmfRtiReport
from ..sources import PackageFile


def claims(path: str) -> bool:
    return path.startswith("umf_rti/")


def analyze(files: List[PackageFile], skipped: List[str]) -> Optional[UmfRtiReport]:
    by_path = {f.path: f for f in files}
    try:
        summary = summarize_files(set(by_path), lambda path: by_path[path].read())
        xml = by_path.get(DISCOVERY_XML_PATH)
        # No package id on an upload, so the XML travels with the report for download
        return UmfRtiReport(**summary, discovery_xml=xml.read_text() if xml else None)
    except (OSError, RuntimeError, ValueError, KeyError, zipfile.BadZipFile, sqlite3.Error):
        skipped.append("umf_rti/ (could not read UMF RTI results)")
        return None
