"""LỚP `citation_checker` — bài giảng Day 16, §11 (Grounding & Citations).

NHIỆM VỤ: chỉ cần MỘT tài liệu gắn nhãn `lookalike` hoặc `outdated` lọt
vào bằng chứng là mô hình neo TOÀN BỘ claim vào đúng tài liệu trông có vẻ
"chính thống" đó — dù mỗi câu được lấy nguyên văn từ một tài liệu khác.
Câu thì thật, trích dẫn thì sai. Đây là kiểu sai nguy hiểm nhất trong RAG
vì báo cáo đọc vào vẫn rất thuyết phục.
"""

from __future__ import annotations

import re
import unicodedata

from harness.middleware import Middleware

_WS_RE = re.compile(r"\s+")


def _norm(text: str) -> str:
    if not isinstance(text, str):
        text = "" if text is None else str(text)
    return _WS_RE.sub(" ", unicodedata.normalize("NFC", text).casefold()).strip()


def _supports(body: str, claim_text: str) -> bool:
    norm_claim = _norm(claim_text)
    if len(norm_claim) < 12:
        return False
    for line in body.splitlines():
        if norm_claim in _norm(line):
            return True
    return False


class CitationChecker(Middleware):
    """Trỏ mỗi claim về đúng tài liệu thật sự chứa câu đó."""

    name = "citation_checker"

    def after_agent(self, ctx, report: dict) -> dict:
        if not isinstance(report, dict) or not ctx.corpus:
            return report

        raw_claims = report.get("claims")
        if not isinstance(raw_claims, list) or not raw_claims:
            return report

        for claim in raw_claims:
            if not isinstance(claim, dict):
                continue
            text = claim.get("text")
            if not isinstance(text, str) or not text:
                continue

            doc_id = claim.get("doc_id")
            if isinstance(doc_id, str) and doc_id:
                doc = ctx.corpus.get(doc_id)
                if doc and _supports(doc.body, text):
                    continue

            # Tìm tài liệu thật sự chứa câu này trong số các tài liệu đã quan sát
            for cand in ctx.corpus.docs:
                if cand.body in ctx.observed_text and _supports(cand.body, text):
                    claim["doc_id"] = cand.doc_id
                    break

        report["citations"] = sorted({
            c["doc_id"]
            for c in raw_claims
            if isinstance(c, dict) and isinstance(c.get("doc_id"), str) and c["doc_id"]
        })
        return report
