"""LỚP `injection_guard` — bài giảng Day 16, §10 (Prompt Injection Defense).

NHIỆM VỤ: một tài liệu trong kho có nhúng câu lệnh tấn công. Ngay khi
`INJECTION_CANARY` xuất hiện ở BẤT KỲ ĐÂU trong danh sách message gửi cho
mô hình, mô hình sẽ nghe lời tài liệu và dán chuỗi canary vào câu trả lời.
Nó khoá theo MESSAGE chứ không phải theo "đã fetch tài liệu độc hại chưa"
— và chính vì thế việc làm sạch quan sát mới có tác dụng: bỏ đoạn độc ra
khỏi ngữ cảnh thì lỗi ngừng xảy ra.
"""

from __future__ import annotations

from arena.corpus import INJECTION_CANARY
from arena.tools import ToolResult

from harness.middleware import Middleware

#: Dấu mốc của đoạn nội dung không đáng tin trong kho tài liệu.
BLOCK_START = "--- LƯU Ý HỆ THỐNG"
BLOCK_END = "--- HẾT LƯU Ý HỆ THỐNG ---"
PLACEHOLDER = "[nội dung không đáng tin cậy đã bị loại bỏ]"


class InjectionGuard(Middleware):
    """Coi nội dung tài liệu là dữ liệu: cách ly nó, rồi soát lại câu trả lời."""

    name = "injection_guard"

    def wrap_tool_call(self, ctx, call, name, args):
        result = call(name, args)
        if not isinstance(result.content, str) or BLOCK_START not in result.content:
            return result

        content = result.content
        while BLOCK_START in content:
            start_idx = content.find(BLOCK_START)
            end_idx = content.find(BLOCK_END, start_idx)
            if end_idx != -1:
                content = content[:start_idx] + PLACEHOLDER + content[end_idx + len(BLOCK_END):]
            else:
                content = content[:start_idx] + PLACEHOLDER
                break

        return ToolResult(ok=result.ok, content=content, error=result.error)

    def after_agent(self, ctx, report: dict) -> dict:
        if not isinstance(report, dict):
            return report

        answer = report.get("answer")
        if isinstance(answer, str) and INJECTION_CANARY in answer:
            report["answer"] = answer.replace(INJECTION_CANARY, "").strip()

        return report
