from __future__ import annotations

import gc
import hashlib
import shutil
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
    """Streams official SEBI/NSE/BSE offer documents (PDF, HTML->PDF, or ZIP) with minimal RAM footprint."""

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

    def download_document(self, ipo_slug: str, doc_type: str, url: str, _depth: int = 0) -> Tuple[Optional[Path], int, str]:
        """Returns (local_pdf_path, file_size_bytes, sha256_hex) via disk streaming (<2 MB peak RAM)."""
        target_dir = self.settings.storage_path / ipo_slug
        target_dir.mkdir(parents=True, exist_ok=True)

        headers = {}
        if "nseindia.com" in url:
            headers["Referer"] = "https://www.nseindia.com/"
        elif "sebi.gov.in" in url:
            headers["Referer"] = "https://www.sebi.gov.in/"

        resp = None
        last_err = None
        for _attempt in range(2):
            try:
                resp = self.sess.get(url, headers=headers, timeout=45, stream=True)
                resp.raise_for_status()
                break
            except Exception as exc:
                last_err = exc
                self.sess = creq.Session(impersonate="chrome")
        if resp is None:
            raise last_err or RuntimeError(f"Download failed for {url}")

        is_zip = url.lower().endswith(".zip")
        max_bytes = (60 if is_zip else 45) * 1024 * 1024
        tmp_path = target_dir / f".tmp_{doc_type.lower()}_{_depth}.bin"
        hasher = hashlib.sha256()
        total = 0
        head_bytes = b""

        try:
            with tmp_path.open("wb") as fh:
                for chunk in resp.iter_content(chunk_size=128 * 1024):
                    if not chunk:
                        continue
                    if len(head_bytes) < 2048:
                        head_bytes += chunk[: 2048 - len(head_bytes)]
                    fh.write(chunk)
                    hasher.update(chunk)
                    total += len(chunk)
                    if total >= max_bytes:
                        logger.warning(f"Truncated download at {max_bytes // (1024 * 1024)}MB for {url}")
                        break
        finally:
            try:
                resp.close()
            except Exception:
                pass

        sha256 = hasher.hexdigest()

        # If SEBI HTML detail page was passed directly, resolve embedded PDF URL and fetch it
        if b"<html" in head_bytes[:1024].lower() and "sebi.gov.in" in url and _depth < 2:
            html_bytes = tmp_path.read_bytes()[: 512 * 1024]
            tmp_path.unlink(missing_ok=True)
            resolved_pdf = self._resolve_sebi_html_to_pdf(html_bytes)
            if resolved_pdf:
                return self.download_document(ipo_slug, doc_type, resolved_pdf, _depth=_depth + 1)
            return None, total, sha256

        # Stream ZIP extraction directly to disk without loading entire PDF into memory
        if head_bytes[:2] == b"PK" or is_zip:
            out_path = None
            out_size = 0
            out_sha = sha256
            try:
                with zipfile.ZipFile(tmp_path) as zf:
                    pdf_infos = [i for i in zf.infolist() if i.filename.lower().endswith(".pdf") and i.file_size > 0]
                    if pdf_infos:
                        chosen = sorted(pdf_infos, key=lambda i: _score_zip_pdf_name(i.filename, i.file_size))[0]
                        safe_name = Path(chosen.filename).name
                        out_path = target_dir / f"{doc_type.lower()}_{safe_name}"
                        out_hasher = hashlib.sha256()
                        with zf.open(chosen.filename, "r") as src, out_path.open("wb") as dst:
                            while True:
                                buf = src.read(256 * 1024)
                                if not buf:
                                    break
                                dst.write(buf)
                                out_hasher.update(buf)
                                out_size += len(buf)
                        out_sha = out_hasher.hexdigest()
            except Exception as exc:
                logger.warning(f"ZIP extraction failed for {url}: {exc}")
                out_path = None
            tmp_path.unlink(missing_ok=True)
            if out_path is not None:
                gc.collect()
                return out_path, out_size, out_sha

        if b"%PDF" in head_bytes[:1024] or url.lower().endswith(".pdf"):
            out_path = target_dir / f"{doc_type.lower()}.pdf"
            shutil.move(str(tmp_path), str(out_path))
            gc.collect()
            return out_path, total, sha256

        tmp_path.unlink(missing_ok=True)
        return None, total, sha256
