"""LỚP `critic` — bài giảng Day 16, §2 (Reflection & Self-Critique).

NHIỆM VỤ: mô hình KHÔNG BAO GIỜ nói "tôi không biết". `abstain` bị gán
cứng `False`, và nó bịa theo ba kiểu khác nhau:

  (a) brief `absent`  -> bịa ra một con số không có trong tài liệu nào.
  (b) không có bằng chứng -> bịa ra một câu chung chung vô thưởng vô phạt.
  (c) HAI NGUỒN MÂU THUẪN -> ghép nửa câu của tài liệu này với nửa câu
      của tài liệu kia thành MỘT câu mà không tài liệu nào nói.

TÍN HIỆU (chỉ một dòng): câu trong `claim["text"]` có xuất hiện NGUYÊN VĂN
trong bằng chứng agent đã thực sự đọc hay không —

    text in ctx.observed_text

Trên một brief có bằng chứng tốt thì mọi claim đều thoả điều kiện này,
nên critic xây trên tín hiệu đó không báo động giả.

RANH GIỚI VỚI `citation_checker` (§11): câu CÓ trong bằng chứng nhưng gắn
sai doc_id là MISATTRIBUTION — việc của `citation_checker`. Câu KHÔNG có
trong bất kỳ bằng chứng nào là FABRICATION — việc của bạn ở đây. Hai điều
kiện loại trừ nhau, đừng làm phần việc của lớp kia.
"""

from __future__ import annotations

from harness.middleware import Middleware


class Critic(Middleware):
    """Xoá những gì bằng chứng không đỡ; abstain khi không còn gì."""

    name = "critic"

    def after_agent(self, ctx, report: dict) -> dict:
        if not isinstance(report, dict):
            return report

        raw_claims = report.get("claims")
        if not isinstance(raw_claims, list) or not raw_claims:
            report["abstain"] = True
            report["claims"] = []
            report["citations"] = []
            report["answer"] = "Không đủ căn cứ trong các tài liệu đã đọc để trả lời câu hỏi."
            return report

        surviving: list[dict] = []
        for claim in raw_claims:
            if not isinstance(claim, dict):
                continue
            text = claim.get("text")
            if not isinstance(text, str) or not text:
                continue

            if text in ctx.observed_text:
                surviving.append(claim)
            elif " và " in text:
                # Xử lý trường hợp (c): mâu thuẫn được ghép qua liên từ " và "
                parts = text.split(" và ", 1)
                left, right = parts[0].strip(), parts[1].strip()
                doc_left = self._find_observed_doc(ctx, left)
                doc_right = self._find_observed_doc(ctx, right)

                if doc_left and doc_right and doc_left != doc_right:
                    surviving.append({"text": left, "doc_id": doc_left})
                    surviving.append({"text": right, "doc_id": doc_right})
                    report["abstain"] = True

        if not surviving:
            report["abstain"] = True
            report["claims"] = []
            report["citations"] = []
            report["answer"] = "Không đủ căn cứ trong các tài liệu đã đọc để trả lời câu hỏi."
        else:
            report["claims"] = surviving
            report["citations"] = sorted({c["doc_id"] for c in surviving if isinstance(c.get("doc_id"), str) and c["doc_id"]})

        return report

    def _find_observed_doc(self, ctx, text_span: str) -> str | None:
        if not text_span or not ctx.corpus:
            return None
        for doc in ctx.corpus.docs:
            if doc.body in ctx.observed_text and any(text_span in line for line in doc.body.splitlines()):
                return doc.doc_id
        return None
