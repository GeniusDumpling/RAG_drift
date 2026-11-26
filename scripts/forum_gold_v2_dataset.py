#!/usr/bin/env python3
"""Validate and render frozen forum-gold-v2 topic-level annotations without DB/LLM access."""

import argparse
import hashlib
import html
import json
import re
import sys
from collections import Counter
from pathlib import Path

from pydantic import Field, field_validator

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "backend"), str(ROOT)]

from app.services.forum_graph.extraction import entity_identity  # noqa: E402
from app.services.forum_graph.schema import (  # noqa: E402
    FORUM_PREDICATES,
    Record,
    TopicEntity,
    TopicRelation,
)
from app.services.forum_graph.source import Material  # noqa: E402
from app.services.forum_graph.windows import topic_total_chars, visible_posts  # noqa: E402
from app.services.knowledge_graph.schema import digest  # noqa: E402
from app.services.video_graph.semantics import RELATION_TYPE_RULES  # noqa: E402

SYMMETRIC = frozenset({"connected_to", "compatible_with"})

DEFAULT_DATASET = ROOT / "scripts/evaluation_data/forum_gold_v2.json"
DEFAULT_OUTPUT = ROOT / "docs/forum-gold-v2-review.html"
VALID_DECISIONS = {"extract", "skip", "defer"}


class GoldTopicEntity(TopicEntity):
    aliases: list[str] = Field(default_factory=list)
    notes: str = ""

    @field_validator("aliases")
    @classmethod
    def check_aliases(cls, values):
        return [v.strip() for v in values if v and v.strip()]


class GoldExclusion(Record):
    id: str
    kind: str = "boundary"
    description: str
    reason: str
    triple_preview: str = ""

    @field_validator("id", "description", "reason")
    @classmethod
    def check_non_empty(cls, value):
        if not value or not value.strip():
            raise ValueError("排除项 id/description/reason 不能为空")
        return value.strip()

    @field_validator("kind")
    @classmethod
    def check_kind(cls, value):
        if value not in {"boundary", "forbidden_relation"}:
            raise ValueError("排除项 kind 必须为 boundary 或 forbidden_relation")
        return value


def unique(values, label):
    values = list(values)
    if len(values) != len(set(values)):
        raise ValueError(f"{label}: 重复标识")


def validate(data):
    if data.get("version") != "forum-gold-v2" or data.get("status") not in {
        "assistant_draft",
        "human_reviewed",
    }:
        raise ValueError("未知数据集版本或审核状态")

    max_topic_chars = int(data.get("max_topic_chars") or 12000)
    items = data.get("items") or []
    if len(items) != 20:
        raise ValueError("forum-gold-v2 必须包含 20 个完整主题 item")

    unique((i["id"] for i in items), "item")
    unique((i["source"]["source_id"] for i in items), "source")
    unique((i["source"]["material"]["content_item_id"] for i in items), "content item")
    if data.get("source_set_hash") != digest([i["source"] for i in items]):
        raise ValueError("冻结来源集合指纹不符")

    counts = Counter(items=len(items))
    forums, decisions, predicates = Counter(), Counter(), Counter()

    for item in items:
        label = item["id"]
        source = item["source"]
        material = Material.model_validate(source["material"])
        if (
            source["source_id"] != material.source_id
            or source["fingerprint"] != material.fingerprint
            or source["semantic_hash"] != material.semantic_hash
        ):
            raise ValueError(f"{label}: 来源指纹不符")

        vis_posts = visible_posts(material)
        total_chars = topic_total_chars(material)
        unique((p.id for p in material.posts), label + " posts")
        unique((p.number for p in material.posts), label + " floors")
        if not material.posts or material.posts[0].number != 1:
            raise ValueError(f"{label}: 缺少主帖")

        forums[material.forum] += 1
        counts["posts"] += len(vis_posts)
        counts["source_chars"] += total_chars

        decision = item.get("decision")
        if decision not in VALID_DECISIONS:
            raise ValueError(f"{label}: 非法 decision={decision!r}")
        decisions[decision] += 1

        reason_code = (item.get("reason_code") or "").strip()
        reason = (item.get("reason") or "").strip()
        if not reason_code or not reason:
            raise ValueError(f"{label}: reason_code 与 reason 不能为空")

        if (
            decision == "defer"
            and reason_code == "topic_too_long"
            and total_chars <= max_topic_chars
        ):
            raise ValueError(f"{label}: topic_too_long 样本字符数未超过 {max_topic_chars}")
        if decision == "extract" and total_chars > max_topic_chars:
            raise ValueError(f"{label}: extract 样本字符数超过上限 {max_topic_chars}")

        raw_entities = item.get("entities") or []
        raw_core = item.get("core_relations") or []
        raw_acceptable = item.get("acceptable_relations") or []
        raw_exclusions = item.get("exclusions") or []

        if decision in {"skip", "defer"}:
            if raw_entities or raw_core or raw_acceptable:
                raise ValueError(f"{label}: {decision} 样本不能标注实体或关系三元组")
        else:
            if not (1 <= len(raw_core) <= 3):
                raise ValueError(f"{label}: extract 样本 core_relations 须为 1 至 3 条")
            if not raw_exclusions:
                raise ValueError(f"{label}: extract 样本须至少包含 1 条边界/反例说明")

        entities = {}
        entity_ids = {}
        unique((e["key"] for e in raw_entities), label + " entities")
        for raw in raw_entities:
            entity = GoldTopicEntity.model_validate(raw)
            ident = entity_identity(material, entity)
            entities[entity.key] = entity
            entity_ids[entity.key] = ident["id"]

        all_relations = [*raw_core, *raw_acceptable]
        unique((r["key"] for r in all_relations), label + " relations")
        seen_triples = set()
        for idx, raw in enumerate(all_relations):
            rel = TopicRelation.model_validate(raw)
            if rel.subject not in entities or rel.object not in entities:
                raise ValueError(f"{label}: 关系 {rel.key} 引用不存在的实体")
            if rel.predicate not in FORUM_PREDICATES:
                raise ValueError(f"{label}: 非法谓词 {rel.predicate}")
            subj = entities[rel.subject]
            obj = entities[rel.object]
            subj_id = entity_ids[rel.subject]
            obj_id = entity_ids[rel.object]
            if subj_id == obj_id:
                raise ValueError(f"{label}: 关系 {rel.key} 主客体相同")
            subj_types, obj_types = RELATION_TYPE_RULES[rel.predicate]
            if subj.entity_type not in subj_types or obj.entity_type not in obj_types:
                raise ValueError(
                    f"{label}: 关系 {rel.key} 端点类型 ({subj.entity_type} -> {obj.entity_type}) "
                    f"不符合 {rel.predicate}"
                )
            pair = (
                tuple(sorted((subj_id, obj_id)))
                if rel.predicate in SYMMETRIC
                else (subj_id, obj_id)
            )
            triple = (pair[0], rel.predicate, pair[1])
            if triple in seen_triples:
                raise ValueError(f"{label}: 关系 {rel.key} 存在重复三元组")
            seen_triples.add(triple)
            if idx < len(raw_core):
                predicates[rel.predicate] += 1

        unique((e["id"] for e in raw_exclusions), label + " exclusions")
        for raw in raw_exclusions:
            GoldExclusion.model_validate(raw)

        if data["status"] == "human_reviewed" and (
            item.get("review", {}).get("status") != "accepted"
            or not item.get("review", {}).get("reviewer")
        ):
            raise ValueError(f"{label}: 尚无逐主题人工确认记录")

        counts["entities"] += len(raw_entities)
        counts["core_relations"] += len(raw_core)
        counts["acceptable_relations"] += len(raw_acceptable)
        counts["exclusions"] += len(raw_exclusions)

    if dict(forums) != data.get("selection", {}).get("forums"):
        raise ValueError("论坛配额与选择记录不符")
    if dict(decisions) != data.get("selection", {}).get("decisions"):
        raise ValueError("决策配额与选择记录不符")
    if data["status"] == "human_reviewed" and not data.get("annotation_provenance", {}).get(
        "human_reviewed"
    ):
        raise ValueError("已审核状态与来源记录不一致")

    return dict(
        status=data["status"],
        counts=dict(counts),
        forums=dict(forums),
        decisions=dict(decisions),
        core_predicates=dict(predicates),
    )


def esc(value):
    # Preserve source whitespace while keeping the generated HTML diff whitespace-clean.
    return re.sub(
        r"[ \t]+(?=\r?$)",
        lambda match: "".join(f"&#{ord(char)};" for char in match.group()),
        html.escape(str(value), quote=True),
        flags=re.MULTILINE,
    )


def render(data, dataset_hash, summary):
    reviewed = data.get("status") == "human_reviewed"
    page_suffix = "已人工复核" if reviewed else "待复核"
    top_badge_cls = "badge-extract" if reviewed else "badge-draft"
    top_badge_text = (
        "human_reviewed · 已人工复核确认"
        if reviewed
        else f'{data["status"]} · 待人工复核'
    )
    parts = [
        """<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>论坛主题级知识图谱 Golden 集 v2 · """
        + esc(page_suffix)
        + """</title>
<style>
:root{font:16px/1.65 system-ui,sans-serif;color:#243443;background:#f5f7fa}
body{max-width:1360px;margin:auto;padding:24px}h1{font-size:1.8rem}h2{font-size:1.35rem}
h3{margin:22px 0 10px}a{color:#056292}button,input,select,textarea{font:inherit}
button{cursor:pointer;background:#165f87;color:white;border:0;border-radius:5px;padding:7px 13px}
button.ghost{background:#eef3f8;color:#1d3549;border:1px solid #c5d4e2}
button.ghost.active{background:#165f87;color:white;border-color:#165f87}
nav,.toolbar,.filter-pills{display:flex;gap:8px;flex-wrap:wrap;align-items:center}
.toolbar{position:sticky;top:0;background:#eaf1f8;padding:12px;z-index:2;
border:1px solid #ccd9e5;border-radius:6px}
.toolbar input{flex:1;min-width:220px;padding:7px}.toolbar small{width:100%}
section{background:white;margin:22px 0;border:1px solid #d5dee8;padding:22px;border-radius:8px}
table{border-collapse:collapse;width:100%;margin:10px 0}
td,th{border:1px solid #d5dee8;padding:9px;text-align:left;vertical-align:top}
th{background:#edf3f8}
code{background:#eef2f6;padding:2px 5px;border-radius:3px;overflow-wrap:anywhere}
pre{white-space:pre-wrap;overflow-wrap:anywhere;background:#f7f8fa;padding:12px;
border-radius:4px;margin:6px 0}
.muted{color:#576c7e;font-size:.9rem}
.badge{display:inline-block;padding:2px 9px;border-radius:4px;font-weight:600;font-size:.9rem}
.badge-draft{background:#fff0c9;color:#6c4b00}
.badge-extract{background:#dff4e4;color:#145a28}
.badge-skip{background:#e4edf5;color:#27445c}
.badge-defer{background:#fde7d9;color:#8a3500}
.decision{display:grid;gap:6px;min-width:155px}
.decision textarea{width:100%;box-sizing:border-box;min-height:58px;font-size:.9rem}
.scroll{overflow:auto}.post{border-top:1px solid #ddd;padding-top:14px;scroll-margin-top:140px}
.post:target{outline:3px solid #e5aa2a}.review-unit[data-verdict="accept"]{background:#f1faf3}
.review-unit[data-verdict="change"],.review-unit[data-verdict="remove"]{background:#fff5e9}
.metrics{display:flex;gap:8px;flex-wrap:wrap;margin:10px 0}
.metrics span{background:#edf3f8;padding:5px 10px;border-radius:4px}
.triple{font-size:1.02rem;line-height:1.5}
.item-head{display:flex;justify-content:space-between;gap:12px;flex-wrap:wrap;
align-items:flex-start}
@media(max-width:700px){body{padding:10px}section{padding:12px}
td,th{padding:7px}.toolbar{position:static}}
@media print{.toolbar,.decision{display:none}section{break-before:page}details>div{display:block}}
</style><body><h1>论坛主题级知识图谱 Golden 集 v2（主题概括版）</h1>
<p><span class="badge """
        + top_badge_cls
        + '">'
        + esc(top_badge_text)
        + """</span> 20 个完整主题（ArduPilot 10 题 + PX4 10 题；
14 题 <code>extract</code> + 4 题 <code>skip</code> + 2 题 <code>defer</code>），
与开发调优集零重叠。所有草稿答案由阅读冻结原帖直接标注，
<code>external_model_calls = 0</code>。</p>"""
    ]
    counts = summary["counts"]
    decisions = summary["decisions"]
    parts.append(
        '<div class="metrics">'
        + "".join(
            f"<span>{esc(label)} <b>{val}</b></span>"
            for label, val in (
                ("主题总数", counts["items"]),
                ("extract", decisions.get("extract", 0)),
                ("skip", decisions.get("skip", 0)),
                ("defer", decisions.get("defer", 0)),
                ("可见帖子", counts["posts"]),
                ("标准实体", counts["entities"]),
                ("核心三元组 (core)", counts["core_relations"]),
                ("备选三元组 (acceptable)", counts["acceptable_relations"]),
                ("边界/禁止反例", counts["exclusions"]),
            )
        )
        + "</div>"
    )
    parts.append(
        "<p>核心三元组谓词分布："
        + esc(summary["core_predicates"])
        + f'；超长主题拦截阈值：<code>{esc(data.get("max_topic_chars", 12000))}</code> 字符。</p>'
    )
    parts.append(
        f'<p class="muted">数据集 SHA-256：<code>{esc(dataset_hash)}</code><br>'
        f'来源集合指纹：<code>{esc(data["source_set_hash"])}</code></p>'
    )
    parts.append(
        "<details><summary>标注口径与复核指南（点开查看）</summary><ol>"
        + "".join(f"<li>{esc(s)}</li>" for s in data["guidelines"])
        + "</ol><p>复核方式：逐题检查门控决策（extract/skip/defer）、实体表、1–3 条核心三元组、"
        "可接受备选三元组及禁止反例；在右侧选择「保留 / 需修改 / 删除」并填写意见，"
        "完成后点击「导出复核意见」保存 JSON。</p></details>"
    )
    parts.append(
        '<div class="toolbar">'
        '<input id="search" aria-label="筛选主题" placeholder="筛选：ID、标题、型号、谓词、原文…">'
        '<div class="filter-pills">'
        '<button type="button" class="ghost active" data-filter="all">全部 (20)</button>'
        '<button type="button" class="ghost" data-filter="extract">extract (14)</button>'
        '<button type="button" class="ghost" data-filter="skip">skip (4)</button>'
        '<button type="button" class="ghost" data-filter="defer">defer (2)</button>'
        '<button type="button" class="ghost" data-filter="pending">未复核</button>'
        "</div>"
        '<button type="button" id="export">导出复核意见</button>'
        '<button type="button" id="expand">展开全部原文</button>'
        '<span id="progress"></span><small id="storage-status" role="status"></small></div>'
    )
    parts.append(
        "<nav>"
        + "".join(
            f'<a href="#{esc(i["id"])}">{esc(i["id"])} · {esc(i["decision"])} · '
            f'{i["source"]["material"]["forum"]}:{i["source"]["material"]["topic_id"]}</a>'
            for i in data["items"]
        )
        + "</nav>"
    )

    def control(key):
        return (
            f'<div class="decision" data-review="{esc(key)}">'
            f'<select aria-label="{esc(key)} 复核决定">'
            '<option value="pending">待复核</option><option value="accept">保留</option>'
            '<option value="change">需修改</option><option value="remove">删除</option></select>'
            f'<textarea aria-label="{esc(key)} 复核备注" '
            'placeholder="修改意见 / 漏标或过严补充"></textarea></div>'
        )

    for item in data["items"]:
        cid = item["id"]
        m = item["source"]["material"]
        mat = Material.model_validate(m)
        vis_posts = visible_posts(mat)
        total_chars = topic_total_chars(mat)
        entities = {e["key"]: e for e in item.get("entities", [])}
        badge_cls = f'badge-{item["decision"]}'

        def table(headers, rows):
            return (
                '<div class="scroll"><table><thead><tr>'
                + "".join(f"<th>{esc(h)}</th>" for h in [*headers, "复核"])
                + "</tr></thead><tbody>"
                + "".join(rows)
                + "</tbody></table></div>"
            )

        def row(key, cells, cid=cid):
            return (
                '<tr class="review-unit">'
                + "".join(f"<td>{c}</td>" for c in cells)
                + f'<td>{control(cid+"."+key)}</td></tr>'
            )

        def ename(key, entities=entities):
            ent = entities[key]
            return f'<b>{esc(ent["canonical_name"])}</b> <code>{esc(key)}</code>'

        parts.append(
            f'<section id="{cid}" class="item" data-decision="{esc(item["decision"])}">'
            f'<div class="item-head"><div><h2>{esc(cid)} · {esc(m["title"])}</h2>'
            f'<p><b>{esc(m["forum"])} / {m["topic_id"]}</b> · '
            f'<a href="{esc(m["url"])}" target="_blank" rel="noreferrer">主题原链接 ↗</a> · '
            f'{len(vis_posts)} 帖 / {total_chars} 字符 · '
            f'<span class="badge {badge_cls}">'
            f'{esc(item["decision"])} · {esc(item["reason_code"])}</span>'
            f'</p><p class="muted">content_item_id：'
            f'<code>{esc(m["content_item_id"])}</code></p></div>'
            f'<div class="review-unit"><b>主题级总评 / 漏标补充</b>'
            f'{control(cid + ".item")}</div></div>'
        )
        parts.append(f'<p><b>门控与判断依据：</b>{esc(item["reason"])}</p>')
        if item.get("annotation_notes"):
            parts.append(
                "<ul>" + "".join(f"<li>{esc(n)}</li>" for n in item["annotation_notes"]) + "</ul>"
            )

        if item["decision"] == "extract":
            parts.append(
                "<h3>标准实体（entities）</h3>"
                + table(
                    ["Key / 规范名", "类型与作用域", "等价别名 / 备注"],
                    [
                        row(
                            f'entity.{e["key"]}',
                            [
                                f'<b>{esc(e["canonical_name"])}</b><br>'
                                f'<code>{esc(e["key"])}</code>',
                                f'<code>{esc(e["entity_type"])}</code><br>'
                                f'<code>{esc(e["scope"])}</code>',
                                (
                                    "aliases: "
                                    + ", ".join(
                                        f"<code>{esc(a)}</code>" for a in e.get("aliases", [])
                                    )
                                    if e.get("aliases")
                                    else "<span class='muted'>无</span>"
                                )
                                + (
                                    f'<div class="muted">{esc(e["notes"])}</div>'
                                    if e.get("notes")
                                    else ""
                                ),
                            ],
                        )
                        for e in item["entities"]
                    ],
                )
            )

            def rel_rows(rows, prefix):
                return [
                    row(
                        f'{prefix}.{r["key"]}',
                        [
                            f'<code>{esc(r["key"])}</code>',
                            '<div class="triple">'
                            + ename(r["subject"])
                            + f' —[<b>{esc(r["predicate"])}</b>]→ '
                            + ename(r["object"])
                            + "</div>"
                            + f"<p>{esc(r['summary'])}</p>",
                            "<pre>"
                            + esc(json.dumps(r.get("qualifiers", {}), ensure_ascii=False, indent=2))
                            + "</pre>",
                        ],
                    )
                    for r in rows
                ]

            parts.append(
                "<h3>核心概括三元组（core_relations，1–3 条）</h3>"
                + table(
                    ["Key", "三元组与依据摘要", "qualifiers"],
                    rel_rows(item["core_relations"], "core"),
                )
            )
            parts.append("<h3>可接受备选三元组（acceptable_relations）</h3>")
            if item.get("acceptable_relations"):
                parts.append(
                    table(
                        ["Key", "备选三元组与依据摘要", "qualifiers"],
                        rel_rows(item["acceptable_relations"], "acceptable"),
                    )
                )
            else:
                parts.append('<p class="muted">本主题无额外备选三元组，核心关系已充分概括。</p>')
        else:
            parts.append(
                f'<p class="muted">本主题期望决策为 <code>{esc(item["decision"])}</code>，'
                "不应产出任何实体或关系三元组。</p>"
            )

        parts.append("<h3>易错边界与禁止反例（exclusions）</h3>")
        if item.get("exclusions"):
            parts.append(
                table(
                    ["ID / 类型", "禁止/边界描述", "判定理由"],
                    [
                        row(
                            f'exclusion.{ex["id"]}',
                            [
                                f'<code>{esc(ex["id"])}</code><br>'
                                f'<code>{esc(ex.get("kind", "boundary"))}</code>',
                                esc(ex["description"])
                                + (
                                    f'<br><code>{esc(ex["triple_preview"])}</code>'
                                    if ex.get("triple_preview")
                                    else ""
                                ),
                                esc(ex["reason"]),
                            ],
                        )
                        for ex in item["exclusions"]
                    ],
                )
            )
        else:
            parts.append('<p class="muted">无额外排除项说明。</p>')

        parts.append(
            '<details class="transcript">'
            "<summary>展开完整冻结原文（全部可见帖子）</summary><div>"
        )
        for p in vis_posts:
            parts.append(
                f'<article class="post" id="{cid}-p{p.id}">'
                f'<h4>#{p.number} · {esc(p.author)}</h4>'
                f'<p class="muted">post_id={p.id} · reply_to={esc(p.reply_to)} · '
                f'accepted={esc(p.accepted)} · '
                f'<a href="{esc(p.url)}" target="_blank" rel="noreferrer">论坛原帖 ↗</a></p>'
                f'<pre>{esc(p.text)}</pre></article>'
            )
        parts.append("</div></details></section>")

    parts.append(REVIEW_JS.replace("__DATASET_HASH__", dataset_hash))
    parts.append("</body></html>")
    return "\n".join(parts)


REVIEW_JS = """<script>
(() => {
  'use strict';
  const datasetHash = '__DATASET_HASH__';
  const storageKey = 'forum-gold-v2-review:' + datasetHash;
  const controls = [...document.querySelectorAll('[data-review]')];
  const progress = document.getElementById('progress');
  const storageStatus = document.getElementById('storage-status');
  let activeFilter = 'all';
  function collect() {
    return Object.fromEntries(controls.map(el => [el.dataset.review, {
      decision: el.querySelector('select').value, notes: el.querySelector('textarea').value
    }]));
  }
  function applyFilters() {
    const term = document.getElementById('search').value.trim().toLowerCase();
    for (const sec of document.querySelectorAll('.item')) {
      const dec = sec.dataset.decision;
      const matchesText = !term || sec.textContent.toLowerCase().includes(term);
      let matchesPill = activeFilter === 'all' || dec === activeFilter;
      if (activeFilter === 'pending') {
        matchesPill = [...sec.querySelectorAll('[data-review] select')].some(
          s => s.value === 'pending'
        );
      }
      sec.hidden = !(matchesText && matchesPill);
    }
  }
  function update() {
    let completed = 0;
    for (const el of controls) {
      const decision = el.querySelector('select').value;
      el.closest('.review-unit').dataset.verdict = decision;
      if (decision !== 'pending') completed++;
    }
    progress.textContent = `已复核 ${completed} / ${controls.length}`;
    applyFilters();
  }
  try {
    const saved = JSON.parse(localStorage.getItem(storageKey) || '{}');
    for (const el of controls) {
      const entry = saved[el.dataset.review];
      if (entry && ['pending','accept','change','remove'].includes(entry.decision)) {
        el.querySelector('select').value = entry.decision;
        el.querySelector('textarea').value = entry.notes || '';
      }
    }
    storageStatus.textContent =
      '复核意见保存在本机浏览器；导出 JSON 后可交回修订并升级为 human_reviewed。';
  } catch (_) {
    storageStatus.textContent = '浏览器未允许本地存储，请使用导出按钮保存复核意见。';
  }
  for (const el of controls) el.addEventListener('input', () => {
    update();
    try { localStorage.setItem(storageKey, JSON.stringify(collect())); }
    catch (_) { storageStatus.textContent = '本地保存失败，请导出复核意见。'; }
  });
  for (const btn of document.querySelectorAll('[data-filter]')) {
    btn.addEventListener('click', () => {
      activeFilter = btn.dataset.filter;
      for (const b of document.querySelectorAll('[data-filter]')) {
        b.classList.toggle('active', b === btn);
      }
      applyFilters();
    });
  }
  update();
  document.getElementById('export').addEventListener('click', () => {
    const data = {version: 'forum-gold-review-v2', dataset_version: 'forum-gold-v2',
      dataset_sha256: datasetHash, exported_at: new Date().toISOString(),
      note: '人工意见草稿；不会自动修改答案或将数据集标为 human_reviewed', reviews: collect()};
    const blob = new Blob([JSON.stringify(data, null, 2) + '\\n'], {type:'application/json'});
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a'); a.href = url; a.download = 'forum-gold-v2-review.json';
    a.click(); setTimeout(() => URL.revokeObjectURL(url), 1000);
  });
  document.getElementById('search').addEventListener('input', applyFilters);
  document.getElementById('expand').addEventListener('click', () => {
    for (const el of document.querySelectorAll('.transcript')) el.open = true;
  });
})();
</script>"""


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["validate", "render"])
    parser.add_argument("--dataset", type=Path, default=DEFAULT_DATASET)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    args = parser.parse_args()
    raw = args.dataset.read_bytes()
    data = json.loads(raw)
    summary = validate(data)
    summary["dataset_sha256"] = hashlib.sha256(raw).hexdigest()
    if args.command == "render":
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(render(data, summary["dataset_sha256"], summary), encoding="utf-8")
        summary["review_output"] = str(args.output)
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
