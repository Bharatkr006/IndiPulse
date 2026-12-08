from __future__ import annotations

import hashlib
import io
import zipfile
from pathlib import Path
from typing import Optional, Tuple
from urllib.parse import parse_qs, urlparse
from bs4 import BeautifulSoup
from curl_cffi import requests as creq

from app.core.config import get_settings
from app.core.logging import logger


def _score_zip_pdf_name(name: str, file_size: int) -> tuple:
    nl = name.lower()
    # Deprioritize General Information Document (GID) and Price Band image ads
    is_gid = 1 if ("gid" in nl or "general information" in nl or "abridged" in nl) else 0
    is_primary = 0 if any(k in nl for k in ("rhp", "drhp", "prospectus", "offer", "basis")) else 1
    return (is_gid, is_primary, -file_size)


class ProspectusDownloader:
    """Downloads official SEBI/NSE/BSE offer documents (PDF, HTML->PDF, or ZIP archives)."""

    def __init__(self) -> None:
        self.settings = get_settings()
        self.sess = creq.Session(impersonate="chrome")

    def _resolve_sebi_html_to_pdf(self, html_bytes: bytes) -> Optional[str]:
        try:
            soup = BeautifulSoup(html_bytes.decode("utf-8", errors="ignore"), "html.parser")
            for iframe in soup.select("iframe"):
                src = iframe.get("src") or ""
                if "file=" in src:
                    qs = parse_qs(urlparse(src).query)
                    if qs.get("file"):
                        return qs["file"][0]
            for a in soup.select("a"):
                href = a.get("href") or ""
                if ".pdf" in href.lower():
                    return href
        except Exception:
            pass
        return None

    def download_document(self, ipo_slug: str, doc_type: str, url: str) -> Tuple[Optional[Path], int, str]:
        """Returns (local_pdf_path, file_size_bytes, sha256_hex)."""
        target_dir = self.settings.storage_path / ipo_slug
        target_dir.mkdir(parents=True, exist_ok=True)

        headers = {}
        if "nseindia.com" in url:
            headers["Referer"] = "https://www.nseindia.com/"
        elif "sebi.gov.in" in url:
            headers["Referer"] = "https://www.sebi.gov.in/"

        resp = None
        last_err = None
        for attempt in range(2):
            try:
                resp = self.sess.get(url, headers=headers, timeout=60, stream=True)
                resp.raise_for_status()
                break
            except Exception as exc:
                last_err = exc
                self.sess = creq.Session(impersonate="chrome")
        if resp is None:
            raise last_err or RuntimeError(f"Download failed for {url}")

        is_zip = url.lower().endswith(".zip")
        max_bytes = (60 if is_zip else 40) * 1024 * 1024
        chunks = []
        total = 0
        for chunk in resp.iter_content(chunk_size=1024 * 256):
            if not chunk:
                continue
            chunks.append(chunk)
            total += len(chunk)
            if total >= max_bytes:
                logger.warning(f"Truncated download at {max_bytes // (1024*1024)}MB for {url}")
                break
        content = b"".join(chunks)

        # If SEBI HTML detail page was passed directly, resolve embedded PDF URL and fetch it
        if b"<html" in content[:1024].lower() and "sebi.gov.in" in url:
            resolved_pdf = self._resolve_sebi_html_to_pdf(content)
            if resolved_pdf:
                return self.download_document(ipo_slug, doc_type, resolved_pdf)

        sha256 = hashlib.sha256(content).hexdigest()

        # Check ZIP vs PDF
        if content[:2] == b"PK" or is_zip:
            try:
                zf = zipfile.ZipFile(io.BytesIO(content))
                pdf_infos = [i for i in zf.infolist() if i.filename.lower().endswith(".pdf") and i.file_size > 0]
                if pdf_infos:
                    chosen = sorted(pdf_infos, key=lambda i: _score_zip_pdf_name(i.filename, i.file_size))[0]
                    pdf_bytes = zf.read(chosen.filename)
                    out_path = target_dir / f"{doc_type.lower()}_{Path(chosen.filename).name}"
                    out_path.write_bytes(pdf_bytes)
                    return out_path, len(pdf_bytes), hashlib.sha256(pdf_bytes).hexdigest()
            except Exception as exc:
                logger.warning(f"ZIP extraction failed for {url}: {exc}")

        if b"%PDF" in content[:1024] or url.lower().endswith(".pdf"):
            out_path = target_dir / f"{doc_type.lower()}.pdf"
            out_path.write_bytes(content)
            return out_path, len(content), sha256

        return None, len(content), sha256
