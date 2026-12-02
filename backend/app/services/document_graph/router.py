"""Lightweight deterministic page router and hybrid page/section case windowing."""

from __future__ import annotations

import re
from dataclasses import dataclass, field

ROUTABLE_KINDS = ("parts", "specifications", "procedure", "led_states", "section")

_NUMBERED_PART_RE = re.compile(r"^\d{1,2}\.\s+[^\n。；;]{1,42}$")
_LED_HEADER_RE = re.compile(r"\bLED\s*[1-4]\b", re.IGNORECASE)
_TOC_LINE_RE = re.compile(r"(?:\.{2,}|…{2,}|\s{2,})\d{1,3}\s*$|\s\d{1,3}$")
_SPEC_UNIT_RE = re.compile(
    r"(?:\b\d+(?:\.\d+)?\s*(?:kg|mm|cm|km|m/s|km/h|mph|mah|wh|dbm|ghz|mhz|khz|hz|mp|fps|gb|tb|mb|min)\b"
    r"|\b\d+(?:\.\d+)?\s+(?:g|m|v|a|w|s)\b"
    r"|°\s*c\b|℃|\b(?:fat32|exfat|jpeg|dng|raw|mp4|mov|h\.264|h\.265|hevc|eirp|microsdxc|uhs-i)\b"
    r"|\b(?:ios|android)\s+\d+(?:\.\d+)?)",
    re.IGNORECASE,
)

_PARTS_KEYWORDS = (
    "部件名称",
    "产品概述",
    "飞行器部件",
    "遥控器部件",
    "overview",
    "product profile",
    "getting to know",
    "parts",
    "components",
    "diagram",
)
_SPECS_KEYWORDS = (
    "规格参数",
    "技术参数",
    "参数表",
    "technical specifications",
    "specifications",
    "dimensions",
)
_PROCEDURE_KEYWORDS = (
    "安装",
    "拆卸",
    "插入",
    "折叠",
    "展开",
    "准备",
    "装配",
    "installing",
    "inserting",
    "removing",
    "mounting",
    "unfolding",
    "folding",
    "preparing",
)
_TOC_KEYWORDS = ("目录", "目 录", "contents", "table of contents")
_LEGAL_KEYWORDS = (
    "fcc",
    "ce ",
    "compliance",
    "declaration of conformity",
    "warranty",
    "disclaimer",
    "版权所有",
    "all rights reserved",
    "免责声明",
    "trademark",
    "著作权",
)
_BOILERPLATE_RE = re.compile(
    r"^(?:©\s*\d{4}.*|.*all rights reserved\.?|.*版权所有.*|\d{1,3})$",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class PageRoute:
    kind: str
    skip: bool = False
    confidence: float = 0.5
    reasons: tuple[str, ...] = field(default_factory=tuple)


def _strip_boilerplate(lines: list[dict]) -> list[str]:
    kept = []
    for row in lines:
        text = " ".join(str(row.get("text", "")).split())
        if not text:
            continue
        if _BOILERPLATE_RE.match(text):
            continue
        kept.append(text)
    return kept


def _slug_case_prefix(manual: dict) -> str:
    brand = (manual.get("brand") or "").strip().upper()
    if brand == "DJI":
        return "DJI"
    if brand == "PARROT":
        return "PARROT"
    raw = re.sub(r"[^A-Za-z0-9]+", "_", (manual.get("model") or brand or "DOC").strip()).strip("_")
    return (raw or "DOC").upper()[:20]


def classify_page(
    page: dict,
    *,
    section_path: str = "",
    total_pages: int | None = None,
) -> PageRoute:
    """Deterministically route a manual page to a multimodal kind, section, or skip."""
    page_no = int(page.get("number", 0) or 0)
    lines = page.get("lines") or []
    regions = page.get("regions") or []
    meaningful = _strip_boilerplate(lines)
    # Also drop single-line running header like manual title if it's short and repeated at top
    joined = "\n".join(meaningful)
    joined_cf = joined.casefold()
    sec_cf = (section_path or "").casefold()
    head_cf = "\n".join(meaningful[:6]).casefold()
    chars = sum(len(t) for t in meaningful)

    # 1. Empty / near-empty non-visual pages
    if not meaningful and not regions:
        return PageRoute(kind="skip", skip=True, confidence=0.95, reasons=("empty_page",))
    if chars < 18 and not regions:
        return PageRoute(kind="skip", skip=True, confidence=0.9, reasons=("low_text_no_regions",))

    # 2. Table of Contents detection
    toc_lines = sum(1 for t in meaningful if _TOC_LINE_RE.search(t))
    if any(k in head_cf or k in sec_cf for k in _TOC_KEYWORDS) and (
        toc_lines >= 3 or len(meaningful) >= 4
    ):
        return PageRoute(kind="skip", skip=True, confidence=0.92, reasons=("table_of_contents",))
    if toc_lines >= 6 and toc_lines >= len(meaningful) * 0.5 and not regions:
        return PageRoute(kind="skip", skip=True, confidence=0.88, reasons=("toc_page_numbers",))

    # 3. LED states (checked before procedure/parts because battery pages can mention power on)
    led_headers = _LED_HEADER_RE.findall(joined)
    has_led_values = any("%" in t or "fully charged" in t.casefold() for t in meaningful)
    if regions and (
        len(set(h.upper().replace(" ", "") for h in led_headers)) >= 4
        or (len(led_headers) >= 3 and has_led_values)
    ):
        return PageRoute(kind="led_states", skip=False, confidence=0.96, reasons=("led_1_4_table",))
    if (
        regions
        and ("电量指示灯" in joined or "led" in joined_cf)
        and has_led_values
        and ("闪烁" in joined or "blinking" in joined_cf or "steady" in joined_cf)
    ):
        return PageRoute(
            kind="led_states", skip=False, confidence=0.88, reasons=("led_state_markers",)
        )

    # 4. Parts diagrams
    numbered_parts = sum(
        1
        for t in meaningful
        if _NUMBERED_PART_RE.match(t) and not t.endswith(("。", ".", ",", "，"))
    )
    spec_hits = sum(1 for t in meaningful if _SPEC_UNIT_RE.search(t))
    if (
        regions
        and any(k in sec_cf or k in head_cf for k in _PARTS_KEYWORDS)
        and numbered_parts >= 2
    ):
        return PageRoute(
            kind="parts", skip=False, confidence=0.94, reasons=("parts_heading_and_numbered_list",)
        )
    if regions and numbered_parts >= 4 and spec_hits < 5:
        return PageRoute(kind="parts", skip=False, confidence=0.9, reasons=("numbered_parts_list",))

    # 5. Technical specifications
    if any(k in sec_cf or k in head_cf for k in _SPECS_KEYWORDS):
        return PageRoute(
            kind="specifications",
            skip=False,
            confidence=0.94,
            reasons=("specs_heading_or_section",),
        )
    if spec_hits >= 5 or (spec_hits >= 3 and len(meaningful) >= 12):
        return PageRoute(
            kind="specifications", skip=False, confidence=0.86, reasons=("high_spec_unit_density",)
        )

    # 6. Visual installation / assembly procedures
    proc_hit = any(k in sec_cf or k in head_cf or k in joined_cf[:500] for k in _PROCEDURE_KEYWORDS)
    if regions and proc_hit:
        return PageRoute(
            kind="procedure",
            skip=False,
            confidence=0.86,
            reasons=("procedure_keywords_with_regions",),
        )

    # 7. Cover / copyright / pure legal pages
    legal_hits = sum(1 for k in _LEGAL_KEYWORDS if k in joined_cf)
    if page_no == 1 and chars < 180 and spec_hits == 0 and numbered_parts < 2:
        return PageRoute(kind="skip", skip=True, confidence=0.85, reasons=("cover_page",))
    if legal_hits >= 3 and not regions and spec_hits == 0 and not proc_hit:
        return PageRoute(kind="skip", skip=True, confidence=0.82, reasons=("legal_boilerplate",))
    if total_pages and page_no >= total_pages - 1 and chars < 80 and not regions:
        return PageRoute(kind="skip", skip=True, confidence=0.8, reasons=("back_cover_page",))

    # 8. General technical section page
    if chars >= 60 or len(meaningful) >= 3 or regions:
        return PageRoute(
            kind="section", skip=False, confidence=0.75, reasons=("technical_section_content",)
        )

    return PageRoute(kind="skip", skip=True, confidence=0.7, reasons=("insufficient_content",))


def _page_chars(page: dict) -> int:
    return sum(len((r.get("text") or "").strip()) for r in page.get("lines") or [])


def build_cases(
    manual: dict,
    *,
    include_general: bool = True,
    max_section_chars: int = 3200,
    max_section_pages: int = 2,
) -> tuple[list[dict], list[dict]]:
    """Build hybrid single-page (visual/spec) and bounded section-level cases."""
    prefix = _slug_case_prefix(manual)
    source_id = manual["id"]
    total_pages = manual.get("pdf_pages")
    pages = sorted(manual.get("pages", {}).values(), key=lambda p: int(p["number"]))

    cases: list[dict] = []
    skipped: list[dict] = []
    section_buffer: list[tuple[dict, PageRoute, str]] = []
    kind_counter: dict[str, int] = {}

    def _next_id(kind: str, page_nums: list[int]) -> tuple[str, str]:
        idx = kind_counter.get(kind, 0) + 1
        kind_counter[kind] = idx
        group_id = f"{prefix}-{source_id[:8]}-{kind}"
        if len(page_nums) == 1:
            return f"{group_id}-p{page_nums[0]}", group_id
        return f"{group_id}-p{page_nums[0]}-p{page_nums[-1]}", group_id

    def _flush_sections() -> None:
        if not section_buffer:
            return
        page_nums = [int(p["number"]) for p, _, _ in section_buffer]
        cid, gid = _next_id("section", page_nums)
        sec_path = section_buffer[0][2]
        reasons = sorted({r for _, route, _ in section_buffer for r in route.reasons})
        parent_chunks: list[str] = []
        seen_chunks: set[str] = set()
        for page_obj, _, _ in section_buffer:
            for chunk_id in page_obj.get("parent_chunk_ids") or []:
                if chunk_id not in seen_chunks:
                    seen_chunks.add(chunk_id)
                    parent_chunks.append(chunk_id)
        cases.append(
            dict(
                id=cid,
                group_id=gid,
                source_id=source_id,
                kind="section",
                pages=page_nums,
                section_path=sec_path,
                routing_reasons=reasons,
                parent_chunk_ids=parent_chunks,
            )
        )
        section_buffer.clear()

    for page_obj in pages:
        pno = int(page_obj["number"])
        sec_path = (page_obj.get("section_path") or "").strip()
        route = classify_page(page_obj, section_path=sec_path, total_pages=total_pages)

        if route.skip or (route.kind == "section" and not include_general):
            _flush_sections()
            skipped.append(
                dict(
                    page=pno,
                    kind=route.kind,
                    section_path=sec_path,
                    reasons=list(route.reasons),
                )
            )
            continue

        if route.kind != "section":
            _flush_sections()
            cid, gid = _next_id(route.kind, [pno])
            cases.append(
                dict(
                    id=cid,
                    group_id=gid,
                    source_id=source_id,
                    kind=route.kind,
                    pages=[pno],
                    section_path=sec_path,
                    routing_reasons=list(route.reasons),
                    parent_chunk_ids=list(page_obj.get("parent_chunk_ids") or []),
                )
            )
            continue

        # Merge consecutive general section pages sharing the same section_path within bounds
        if section_buffer:
            prev_sec = section_buffer[0][2]
            buf_chars = sum(_page_chars(p) for p, _, _ in section_buffer)
            if (
                sec_path != prev_sec
                or not sec_path
                or len(section_buffer) >= max_section_pages
                or buf_chars + _page_chars(page_obj) > max_section_chars
            ):
                _flush_sections()
        section_buffer.append((page_obj, route, sec_path))

    _flush_sections()
    return cases, skipped
