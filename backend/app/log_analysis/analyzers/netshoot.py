"""Reads the PCAP inventory from Netshoot capture archives in a diagnostic package."""

import io
import json
import zipfile
from typing import List, Optional

from ..schemas import NetshootCapture, NetshootReport
from ..sources import PackageFile

MAX_MANIFEST_BYTES = 5 * 1024 * 1024


def claims(path: str) -> bool:
    return path.startswith("netshoot/")


def analyze(files: List[PackageFile], skipped: List[str]) -> Optional[NetshootReport]:
    captures = []

    for package_file in sorted(files, key=lambda item: item.path):
        parts = package_file.path.split("/")
        if len(parts) != 3 or not package_file.path.lower().endswith(".zip"):
            skipped.append(f"{package_file.path} (not a Netshoot capture archive)")
            continue

        try:
            with zipfile.ZipFile(io.BytesIO(package_file.read())) as archive:
                manifest_info = archive.getinfo("manifest.json")
                if manifest_info.file_size > MAX_MANIFEST_BYTES:
                    raise ValueError("capture manifest is too large")
                manifest = json.loads(archive.read(manifest_info))
                archive_names = set(archive.namelist())

            if not isinstance(manifest, dict) or not isinstance(
                manifest.get("captures"), list
            ):
                raise ValueError("invalid capture manifest")

            for capture in manifest["captures"]:
                if not isinstance(capture, dict):
                    skipped.append(
                        f"{package_file.path} (invalid capture manifest entry)"
                    )
                    continue

                pcap_file = capture.get("pcap_file")
                if not isinstance(pcap_file, str) or not pcap_file:
                    continue

                if pcap_file not in archive_names:
                    skipped.append(
                        f"{package_file.path} (manifest references missing PCAP file)"
                    )
                    continue

                target = capture.get("target")
                packet_count = capture.get("packet_count")
                if isinstance(packet_count, bool) or not isinstance(packet_count, int):
                    packet_count = None

                captures.append(
                    NetshootCapture(
                        node=parts[1],
                        target=target if isinstance(target, dict) else {},
                        pcap_file=pcap_file,
                        pcap_status=capture.get("pcap_status")
                        if isinstance(capture.get("pcap_status"), str)
                        else "unknown",
                        packet_count=packet_count,
                    )
                )
        except (
            OSError,
            RuntimeError,
            ValueError,
            zipfile.BadZipFile,
            KeyError,
        ):
            skipped.append(f"{package_file.path} (could not read Netshoot capture archive)")

    return NetshootReport(captures=captures)
