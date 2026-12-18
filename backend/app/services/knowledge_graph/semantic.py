"""Two-stage semantic alignment with on-demand minimal context verification."""

from __future__ import annotations

import asyncio
import re
from collections import deque
from dataclasses import dataclass

from app.services.forum_graph.client import TruncatedResponseError

from .schema import Publication

STAGE1_BATCH_SIZE = 35
STAGE2_BATCH_SIZE = 20
STAGE2_MAX_CHARS = 8000
MAX_CONCURRENCY = 4
BATCH_SIZE = STAGE1_BATCH_SIZE

AMBIGUOUS_NAME_RE = re.compile(
    r"(?:"
    r"\b(?:buttons?|switch(?:es)?|indicators?|leds?|lights?|cables?|cords?|ports?|"
    r"batter(?:y|ies)|icons?|screens?|menus?|slots?|connectors?|adapters?|"
    r"sensors?|cameras?)\b"
    r"|按键|按钮|开关|指示灯|连接线|转接线|数据线|接口|电池|图标|屏幕|菜单|卡槽|传感器|相机"
    r")",
    re.IGNORECASE,
)

PROMPT = """判断无人机知识图谱中两个候选实体是否指代同一现实对象。
输入为 JSON：包含可选机型上下文 model（非空时实体名可能已省略该机型前缀），以及候选列表 pairs（每项含 id、实体名 a/b 及可选实体类型 ta/tb、作用域 sa/sb）。

判定与分流规则：
1. 高置信同一对象 → 放入 same：
   - 跨语言翻译、官方名称与常用简称/缩写、语义等价的同义表达。
   - 明确指向同一部件、通用部件类别、功能或系统，且未改变设备归属或语义范围（即使两侧作用域均为 local）。
2. 明确不同对象 → same 与 uncertain 均不放入：
   - 型号、大版本或套装差异：不同代际/后缀型号、不同主版本软件、品牌与具体机型、单机与套装。
   - 明确的设备归属冲突：分属不同宿主设备或载体（如机身本体、遥控端、软件界面等）。
   - 整体与局部、上位与下位：总成与附属零件、通用大类与具体子类或独立硬件模块。
   - 方向、位置与外观标记差异：左右/前后/上下或有无特定标记不一致；泛指整组与其中单一子项。
   - 实体范畴混淆：不同用途的操作控件、物理硬件与抽象软件功能、界面交互元素与实体硬件、完整系统与单一开关/子功能。
   - 协议消息与通用概念混淆：特定通信协议中的具体报文/消息定义，与通用数据项、抽象概念或普通代码字段。
   - 物理硬件模块与抽象技术/信号混淆：实体硬件部件与抽象技术概念或信号来源。
3. 信息不足需结合原文语境复核 → 放入 uncertain：
   - 省略设备归属，仅凭名称无法确认是否指向同一宿主设备。
   - 同一机型或领域语境下仅存在省略方位/修饰语、繁简或地区术语差异、或疑似语音转写近音错拼，仅凭名称难以确认是否指向同一对象。
   - 仅凭名称无法确认是默认标配配件还是通用可换配件，或无法确认是界面虚拟元素还是实体硬件。
   - 仅凭名称无法确认是特定协议消息还是通用概念，或无法区分物理硬件与抽象技术/信号。
   - 若仅高度相关或明显不同，不要放入 uncertain，直接排除。

仅返回合法 JSON：{"same":[编号整数],"uncertain":[编号整数]}，两组互不相交且升序去重，无需解释。"""

VERIFY_PROMPT = """结合最小原文语境，复核无人机知识图谱中两个候选实体是否指代同一现实对象。
输入为 JSON：包含可选机型上下文 model，以及候选列表 pairs（每项含 id、src、a/b 名称、可选类型 ta/tb、作用域 sa/sb、最小语境 ctx_a/ctx_b）。
语境中 `[[...]]` 标出了实体在原文中的精确出现位置，请重点核对 `[[...]]` 所在分句的主语、修饰与场景。

复核举证原则（按 src 区分）：
- 若 src="uncertain"：一阶段因缺少语境未作决定，须由 ctx_a/ctx_b 明确证实两端指向同一宿主设备的同一对象、同一默认配件、同一协议消息或同一功能/系统，才放入 same；语境不足或存疑则不合并。
- 若 src="same"：一阶段已从名称判为同一对象，默认保留放入 same；仅当语境或类型给出明确反证时才推翻。若两侧同指同一通用部件类别，或语境仅为中性说明、通用提示、未重复型号名，不要仅因缺少显式证实或作用域为 local 而误杀。

下列明确反证必须推翻（无论 src 为何，均不得放入 same）：
1. 宿主设备归属冲突：语境表明两端分属不同设备或组件载体。
2. 界面虚拟项 vs 实体硬件：`[[...]]` 落在软件界面按钮、菜单开关或视图切换项，而另一侧为物理按键或实体硬件。
3. 语境多设备泛指：同一句明确同时泛指多个不同设备上的同类部件，无法唯一对应单侧对象。
4. 通用配件类别 vs 特定规格型号：一侧泛指通用可换类别，另一侧特指某一规格接口，且语境未证实两者指代同一默认附带配件。
5. 协议消息 vs 通用数据/概念：一侧语境明确指特定通信协议报文，另一侧仅为通用数据项或抽象概念。
6. 单一功能/开关 vs 硬件感知系统：一侧为设置菜单开关或抽象功能概念，另一侧为物理感知系统。
7. 物理硬件模块 vs 抽象技术/信号：一侧语境明确指物理安装的硬件部件，另一侧语境仅指抽象技术、定位轨迹或信号来源。
8. 任何型号、主版本、方向、标记、整体与局部零件冲突。

仅返回合法 JSON：{"same":[确认为同一对象的编号整数]}，编号升序去重，无需解释。"""


@dataclass(frozen=True)
class EntityContext:
    text: str
    unowned_local: bool
    scope_kind: str


@dataclass(frozen=True)
class Candidate:
    left_id: str
    right_id: str
    model: str
    left_name: str
    right_name: str
    left_type: str = ""
    right_type: str = ""
    left_scope: str = ""
    right_scope: str = ""
    left_context: str = ""
    right_context: str = ""
    left_unowned_local: bool = False
    right_unowned_local: bool = False
    score: float = 0.0


def _collapse(text: str, limit: int = 120) -> str:
    cleaned = " ".join(str(text or "").split())
    if len(cleaned) <= limit:
        return cleaned
    return cleaned[: limit - 1].rstrip() + "…"


def _strip_model(name: str, model: str) -> str:
    return name.removeprefix(model + " ") if model else name


def _highlight_window(text: str, start: int, end: int, radius: int = 65) -> str:
    if not text or start < 0 or end <= start or end > len(text):
        return ""
    lo = max(0, start - radius)
    hi = min(len(text), end + radius)
    prefix = "…" if lo > 0 else ""
    suffix = "…" if hi < len(text) else ""
    window = f"{prefix}{text[lo:start]}[[{text[start:end]}]]{text[end:hi]}{suffix}"
    return " ".join(window.split())


def scope_kind(scope: str) -> str:
    if not scope:
        return ""
    if scope == "v2:global" or scope == "global":
        return "global"
    if scope.startswith("v2:product:"):
        return "product"
    if scope.startswith(("v2:video:", "forum-v2:topic:")):
        return "local"
    return scope.split(":")[1] if ":" in scope else scope


def _is_ambiguous_name(name: str) -> bool:
    return bool(AMBIGUOUS_NAME_RE.search(name or ""))


def build_entity_contexts(
    publications: list[Publication],
    *,
    video_chunks: dict[str, str] | None = None,
    manual_sections: dict[tuple[str, int], str] | None = None,
) -> dict[tuple[str, str], EntityContext]:
    """Deterministically build concise multi-mention ownership + highlighted-span context."""
    chunks = video_chunks or {}
    sections = manual_sections or {}
    contexts: dict[tuple[str, str], EntityContext] = {}

    for pub in publications:
        model = str(pub.metadata.get("model") or "")
        names = {e.id: e.name for e in pub.entities}
        owners_by_id: dict[str, list[str]] = {}
        fact_quotes_by_id: dict[str, list[str]] = {}

        for fact in pub.facts:
            if fact.predicate == "contains" and fact.assertion == "asserted" and fact.object:
                owner = _strip_model(names.get(fact.subject, ""), model)
                if owner:
                    bucket = owners_by_id.setdefault(fact.object, [])
                    if owner not in bucket:
                        bucket.append(owner)
            ev_quote = fact.evidence[0].quote if fact.evidence else ""
            if ev_quote:
                for eid in (fact.subject, fact.object):
                    if eid:
                        bucket = fact_quotes_by_id.setdefault(eid, [])
                        if ev_quote not in bucket:
                            bucket.append(ev_quote)

        for entity in pub.entities:
            owners = owners_by_id.get(entity.id, [])
            skind = scope_kind(entity.scope)
            unowned_local = skind == "local" and not owners
            snippet = ""
            section = ""

            if pub.source_type == "video":
                spans: list[tuple[str, int, int]] = []
                for mention in entity.mentions:
                    loc = mention.locator
                    cid = loc.get("chunk_id")
                    start, end = loc.get("char_start"), loc.get("char_end")
                    if (
                        isinstance(cid, str)
                        and cid in chunks
                        and isinstance(start, int)
                        and isinstance(end, int)
                    ):
                        # Avoid overlapping duplicate spans in the same chunk.
                        if any(c == cid and abs(s - start) < 40 for c, s, _ in spans):
                            continue
                        spans.append((cid, start, end))
                        if len(spans) >= 2:
                            break
                if spans:
                    radius = 50 if len(spans) > 1 else 65
                    windows = [_highlight_window(chunks[c], s, e, radius=radius) for c, s, e in spans]
                    snippet = " / ".join(w for w in windows if w)
                if not snippet:
                    for mention in entity.mentions:
                        iq = mention.locator.get("identity_quote")
                        if isinstance(iq, str) and len(iq.strip()) > len(mention.quote.strip()):
                            snippet = _collapse(iq, 120)
                            break
                if not snippet and fact_quotes_by_id.get(entity.id):
                    snippet = _collapse(fact_quotes_by_id[entity.id][0], 120)
            elif pub.source_type == "document":
                quotes: list[str] = []
                for m in entity.mentions:
                    q = _collapse(m.quote, 100)
                    if q and q not in quotes:
                        quotes.append(q)
                informative = [q for q in quotes if len(q) > len(entity.name) + 6]
                if informative:
                    top = sorted(informative, key=len, reverse=True)[:2]
                    snippet = " / ".join(
                        _collapse(q, 75 if len(top) > 1 else 100) for q in top
                    )
                elif fact_quotes_by_id.get(entity.id):
                    fquotes = [_collapse(q, 100) for q in fact_quotes_by_id[entity.id]]
                    top = sorted(dict.fromkeys(fquotes), key=len, reverse=True)[:2]
                    snippet = " / ".join(
                        _collapse(q, 75 if len(top) > 1 else 100) for q in top
                    )
                elif quotes:
                    snippet = max(quotes, key=len)
                pages = []
                for mention in entity.mentions:
                    page = mention.locator.get("page")
                    if isinstance(page, int) and page not in pages:
                        pages.append(page)
                sec_list = []
                for page in pages:
                    sec = sections.get((pub.external_id, page))
                    if sec and sec not in sec_list:
                        sec_list.append(sec)
                        if len(sec_list) >= 2:
                            break
                if sec_list:
                    section = "; ".join(sec_list)
                elif pages:
                    section = ",".join(f"p.{p}" for p in pages[:2])
            else:
                if fact_quotes_by_id.get(entity.id):
                    top = [_collapse(q, 80) for q in fact_quotes_by_id[entity.id][:2]]
                    snippet = " / ".join(top)
                if pub.title:
                    section = _collapse(pub.title, 45)

            parts = []
            if owners:
                parts.append("所属:" + ",".join(owners[:3]))
            if section:
                parts.append(f"[{section}]")
            if snippet:
                parts.append(snippet)
            contexts[(pub.source_id, entity.id)] = EntityContext(
                text=" | ".join(parts),
                unowned_local=unowned_local,
                scope_kind=skind,
            )
    return contexts


def _coerce_candidate(item: Candidate | tuple) -> Candidate:
    if isinstance(item, Candidate):
        return item
    left, right, model, a, b = item
    return Candidate(left_id=left, right_id=right, model=model, left_name=a, right_name=b)


def _parse_indices(values: object, upper: int) -> set[int]:
    if values is None:
        return set()
    if not isinstance(values, list):
        raise ValueError("模型返回候选编号列表格式无效")
    parsed = set()
    for i in values:
        if type(i) is not int or not 1 <= i <= upper:
            raise ValueError("模型返回未知候选编号")
        parsed.add(i)
    return parsed


def _needs_stage2(cand: Candidate, status: str) -> bool:
    if not (cand.left_context or cand.right_context):
        return False
    if status == "uncertain":
        return True
    if status != "same":
        return False
    if _is_ambiguous_name(cand.left_name) or _is_ambiguous_name(cand.right_name):
        return True
    if cand.left_type and cand.right_type and cand.left_type != cand.right_type:
        return True
    return cand.left_scope == "local" and cand.right_scope == "local"


def _pack_connected_batches(
    rows: list,
    *,
    max_items: int,
    max_chars: int | None,
    row_nodes,
    row_chars,
    row_score=None,
) -> list[list]:
    """Group rows by connected entity components and greedily bin-pack into batches.

    When row_score is supplied with non-zero scores, components and oversized-component
    splits are stratified by descending retrieval confidence to prevent positive-rate
    dilution in large candidate pools.
    """
    if not rows:
        return []
    if max_items < 1:
        raise ValueError("max_items 必须大于等于 1")

    scores = [float(row_score(r)) for r in rows] if row_score is not None else None
    use_scores = bool(scores and any(s > 0.0 for s in scores))

    node_to_indices: dict[tuple[str, str], list[int]] = {}
    for idx, row in enumerate(rows):
        for node in row_nodes(row):
            node_to_indices.setdefault(node, []).append(idx)

    visited = [False] * len(rows)
    components: list[list[int]] = []
    for start in range(len(rows)):
        if visited[start]:
            continue
        queue = deque([start])
        visited[start] = True
        order: list[int] = []
        while queue:
            cur = queue.popleft()
            order.append(cur)
            for node in row_nodes(rows[cur]):
                for nxt in node_to_indices.get(node, ()):
                    if not visited[nxt]:
                        visited[nxt] = True
                        queue.append(nxt)
        components.append(order)

    if use_scores and scores is not None:
        components.sort(key=lambda comp: max(scores[i] for i in comp), reverse=True)

    def fits(cur_len: int, cur_chars: int, add_len: int, add_chars: int) -> bool:
        if cur_len + add_len > max_items:
            return False
        if max_chars is not None and cur_len > 0 and cur_chars + add_chars > max_chars:
            return False
        return True

    batches: list[list] = []
    current: list = []
    current_chars = 0

    for comp in components:
        if use_scores and scores is not None and len(comp) > max_items:
            comp_rows = [rows[i] for i in sorted(comp, key=lambda idx: scores[idx], reverse=True)]
        else:
            comp_rows = [rows[i] for i in comp]
        comp_chars = sum(row_chars(r) for r in comp_rows)
        if fits(len(current), current_chars, len(comp_rows), comp_chars):
            current.extend(comp_rows)
            current_chars += comp_chars
            continue
        if current:
            batches.append(current)
            current = []
            current_chars = 0
        if fits(0, 0, len(comp_rows), comp_chars):
            current = list(comp_rows)
            current_chars = comp_chars
            continue
        # Oversized component: split along BFS order while respecting item and char limits.
        sub: list = []
        sub_chars = 0
        for row in comp_rows:
            rc = row_chars(row)
            if sub and not fits(len(sub), sub_chars, 1, rc):
                batches.append(sub)
                sub = []
                sub_chars = 0
            sub.append(row)
            sub_chars += rc
        if sub:
            current = sub
            current_chars = sub_chars

    if current:
        batches.append(current)
    return batches


async def _run_batch_with_halving(
    client,
    semaphore: asyncio.Semaphore,
    stage: str,
    prompt: str,
    model: str,
    batch: list,
    build_row,
    parse_result,
    halving_counter: list[int],
):
    payload_pairs = [build_row(idx, row) for idx, row in enumerate(batch, 1)]
    try:
        async with semaphore:
            result = await client.request(stage, prompt, {"model": model, "pairs": payload_pairs})
    except TruncatedResponseError:
        if len(batch) <= 1:
            raise
        halving_counter[0] += 1
        mid = len(batch) // 2
        left_res, right_res = await asyncio.gather(
            _run_batch_with_halving(
                client,
                semaphore,
                stage,
                prompt,
                model,
                batch[:mid],
                build_row,
                parse_result,
                halving_counter,
            ),
            _run_batch_with_halving(
                client,
                semaphore,
                stage,
                prompt,
                model,
                batch[mid:],
                build_row,
                parse_result,
                halving_counter,
            ),
        )
        return left_res, right_res, True
    return parse_result(result, batch), None, False


def _flatten_stage1(node, same_out: list[Candidate], uncertain_out: list[Candidate]) -> None:
    first, second, split = node
    if split:
        _flatten_stage1(first, same_out, uncertain_out)
        _flatten_stage1(second, same_out, uncertain_out)
    else:
        same_items, uncertain_items = first
        same_out.extend(same_items)
        uncertain_out.extend(uncertain_items)


def _flatten_stage2(node, confirmed_out: list[tuple[str, str]]) -> None:
    first, second, split = node
    if split:
        _flatten_stage2(first, confirmed_out)
        _flatten_stage2(second, confirmed_out)
    else:
        confirmed_out.extend(first)


async def semantic_matches(
    client,
    candidates,
    *,
    batch_size: int | None = None,
    stage1_batch_size: int = STAGE1_BATCH_SIZE,
    stage2_batch_size: int = STAGE2_BATCH_SIZE,
    stage2_max_chars: int = STAGE2_MAX_CHARS,
    max_concurrency: int = MAX_CONCURRENCY,
    return_stats: bool = False,
):
    """Run Stage 1 screening and targeted Stage 2 verification with connected-component batching."""
    items = [_coerce_candidate(item) for item in candidates]
    s1_limit = batch_size if batch_size is not None else stage1_batch_size
    s2_limit = batch_size if batch_size is not None else stage2_batch_size
    semaphore = asyncio.Semaphore(max(1, max_concurrency))

    # Stage 1: deduplicate by (stripped_a, ta, sa, stripped_b, tb, sb) per model.
    groups: dict[str, dict[tuple[str, str, str, str, str, str], list[Candidate]]] = {}
    for cand in items:
        key = (
            _strip_model(cand.left_name, cand.model),
            cand.left_type,
            cand.left_scope,
            _strip_model(cand.right_name, cand.model),
            cand.right_type,
            cand.right_scope,
        )
        groups.setdefault(cand.model, {}).setdefault(key, []).append(cand)

    stage1_unique = sum(len(pairs) for pairs in groups.values())
    stage1_halvings = [0]

    def build_s1_row(idx: int, entry) -> dict[str, object]:
        (a, ta, sa, b, tb, sb), _ = entry
        row: dict[str, object] = {"id": idx, "a": a, "b": b}
        if ta:
            row["ta"] = ta
        if sa:
            row["sa"] = sa
        if tb:
            row["tb"] = tb
        if sb:
            row["sb"] = sb
        return row

    def parse_s1_result(result: dict, batch: list) -> tuple[list[Candidate], list[Candidate]]:
        same_ids = _parse_indices(result.get("same"), len(batch))
        uncertain_ids = _parse_indices(result.get("uncertain"), len(batch)) - same_ids
        same_items: list[Candidate] = []
        uncertain_items: list[Candidate] = []
        for idx in sorted(same_ids):
            same_items.extend(batch[idx - 1][1])
        for idx in sorted(uncertain_ids):
            uncertain_items.extend(batch[idx - 1][1])
        return same_items, uncertain_items

    s1_tasks = []
    for model, pairs in groups.items():
        batches = _pack_connected_batches(
            list(pairs.items()),
            max_items=s1_limit,
            max_chars=None,
            row_nodes=lambda entry: (("L", entry[0][0]), ("R", entry[0][3])),
            row_chars=lambda entry: len(entry[0][0]) + len(entry[0][3]),
            row_score=lambda entry: max(c.score for c in entry[1]),
        )
        for batch in batches:
            s1_tasks.append(
                _run_batch_with_halving(
                    client,
                    semaphore,
                    "alignment",
                    PROMPT,
                    model,
                    batch,
                    build_s1_row,
                    parse_s1_result,
                    stage1_halvings,
                )
            )

    stage1_same: list[Candidate] = []
    stage1_uncertain: list[Candidate] = []
    for node in await asyncio.gather(*s1_tasks):
        _flatten_stage1(node, stage1_same, stage1_uncertain)

    direct_matches: list[tuple[str, str]] = []
    escalated: list[tuple[str, Candidate]] = []

    for cand in stage1_same:
        if _needs_stage2(cand, "same"):
            escalated.append(("same", cand))
        else:
            direct_matches.append((cand.left_id, cand.right_id))

    for cand in stage1_uncertain:
        if _needs_stage2(cand, "uncertain"):
            escalated.append(("uncertain", cand))

    # Stage 2: deduplicate WITH src + context so distinct contexts never collapse.
    verify_groups: dict[
        str, dict[tuple[str, str, str, str, str, str, str, str, str], list[Candidate]]
    ] = {}
    for src, cand in escalated:
        key = (
            src,
            _strip_model(cand.left_name, cand.model),
            cand.left_type,
            cand.left_scope,
            cand.left_context,
            _strip_model(cand.right_name, cand.model),
            cand.right_type,
            cand.right_scope,
            cand.right_context,
        )
        verify_groups.setdefault(cand.model, {}).setdefault(key, []).append(cand)

    stage2_unique = sum(len(pairs) for pairs in verify_groups.values())
    stage2_halvings = [0]

    def build_s2_row(idx: int, entry) -> dict[str, object]:
        (src, a, ta, sa, ctx_a, b, tb, sb, ctx_b), _ = entry
        row: dict[str, object] = {"id": idx, "src": src, "a": a, "b": b}
        if ta:
            row["ta"] = ta
        if sa:
            row["sa"] = sa
        if ctx_a:
            row["ctx_a"] = ctx_a
        if tb:
            row["tb"] = tb
        if sb:
            row["sb"] = sb
        if ctx_b:
            row["ctx_b"] = ctx_b
        return row

    def parse_s2_result(result: dict, batch: list) -> list[tuple[str, str]]:
        confirmed_ids = _parse_indices(result.get("same"), len(batch))
        out: list[tuple[str, str]] = []
        for idx in sorted(confirmed_ids):
            for cand in batch[idx - 1][1]:
                out.append((cand.left_id, cand.right_id))
        return out

    s2_tasks = []
    for model, pairs in verify_groups.items():
        batches = _pack_connected_batches(
            list(pairs.items()),
            max_items=s2_limit,
            max_chars=stage2_max_chars,
            row_nodes=lambda entry: (("L", entry[0][1]), ("R", entry[0][5])),
            row_chars=lambda entry: (
                len(entry[0][1]) + len(entry[0][4]) + len(entry[0][5]) + len(entry[0][8])
            ),
        )
        for batch in batches:
            s2_tasks.append(
                _run_batch_with_halving(
                    client,
                    semaphore,
                    "alignment_verify",
                    VERIFY_PROMPT,
                    model,
                    batch,
                    build_s2_row,
                    parse_s2_result,
                    stage2_halvings,
                )
            )

    stage2_confirmed: list[tuple[str, str]] = []
    for node in await asyncio.gather(*s2_tasks):
        _flatten_stage2(node, stage2_confirmed)

    matches = direct_matches + stage2_confirmed
    if return_stats:
        stats = dict(
            unique_inputs=stage1_unique,
            stage1_unique=stage1_unique,
            stage1_batches=len(s1_tasks),
            stage1_halvings=stage1_halvings[0],
            stage1_same=len(stage1_same),
            stage1_uncertain=len(stage1_uncertain),
            stage2_candidates=len(escalated),
            stage2_unique=stage2_unique,
            stage2_batches=len(s2_tasks),
            stage2_halvings=stage2_halvings[0],
            stage2_confirmed=len(stage2_confirmed),
            stage2_rejected=len(escalated) - len(stage2_confirmed),
            stage1_direct_matches=direct_matches,
            stage2_confirmed_matches=stage2_confirmed,
        )
        return matches, stats
    return matches, stage1_unique
