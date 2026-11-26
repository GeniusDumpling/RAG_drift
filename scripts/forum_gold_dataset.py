#!/usr/bin/env python3
"""Validate and render frozen forum gold annotations without database/model access."""

import argparse
import hashlib
import html
import json
import re
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "backend"), str(ROOT)]

from app.services.forum_graph.schema import (  # noqa: E402
    Assessment,
    Case,
    Claim,
    EntityCandidate,
    Evaluation,
    Span,
)
from app.services.forum_graph.source import Material, map_span  # noqa: E402
from app.services.knowledge_graph.schema import digest  # noqa: E402

DEFAULT_DATASET = ROOT / "scripts/evaluation_data/forum_gold_v1.json"
DEFAULT_OUTPUT = ROOT / "docs/forum-gold-v1-review.html"


def unique(values, label):
    values = list(values)
    if len(values) != len(set(values)):
        raise ValueError(f"{label}: 重复标识")


def validate(data):
    if data["version"] != "forum-gold-v1" or data["status"] not in {
        "assistant_draft",
        "human_reviewed",
    }:
        raise ValueError("未知数据集版本或审核状态")
    items = data["items"]
    if len(items) != 10:
        raise ValueError("本版本必须包含 10 个完整主题 item")
    unique((i["id"] for i in items), "item")
    unique((i["source"]["source_id"] for i in items), "source")
    unique((i["source"]["material"]["content_item_id"] for i in items), "content item")
    if data["source_set_hash"] != digest([i["source"] for i in items]):
        raise ValueError("冻结来源集合指纹不符")
    counts = Counter(items=len(items))
    forums, kinds, acts = Counter(), Counter(), Counter()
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
        forums[material.forum] += 1
        counts["posts"] += len(material.posts)
        counts["source_chars"] += sum(len(p.text) for p in material.posts)
        unique((p.id for p in material.posts), label + " posts")
        unique((p.number for p in material.posts), label + " floors")
        if not material.posts or material.posts[0].number != 1:
            raise ValueError(f"{label}: 缺少主帖")
        posts = {p.id: p for p in material.posts}

        def spans(rows, *, authored=False, label=label, posts=posts, material=material):
            if not rows:
                raise ValueError(f"{label}: 证据不能为空")
            for raw in rows:
                span = Span.model_validate(raw)
                post = posts[span.post_id]
                if (
                    not post.available
                    or span.end is None
                    or post.text[span.start : span.end] != span.quote
                ):
                    raise ValueError(f"{label}: 原文证据或字符区间不符")
                if authored and any(
                    span.start < q["end"] and span.end > q["start"] for q in post.quotes
                ):
                    raise ValueError(f"{label}: 将引用内容误作当前作者发言")
                if not map_span(material, span):
                    raise ValueError(f"{label}: 证据未被冻结的检索 chunk 连续覆盖")
                counts["evidence_references"] += 1

        gate = Assessment.model_validate(item["assessment"])
        if gate.decision != "extract":
            raise ValueError(f"{label}: 样本未同时通过技术相关性和价值判断")
        spans(item["assessment"]["supporting_spans"], authored=True)
        cases = {c["anchor_post_id"]: Case.model_validate(c) for c in item["cases"]}
        if len(cases) != len(item["cases"]) or not cases.keys() <= posts.keys():
            raise ValueError(f"{label}: 案例锚点重复或不存在")
        for raw in item["cases"]:
            spans(raw["evidence"], authored=True)
        entities = {e["key"]: EntityCandidate.model_validate(e) for e in item["entities"]}
        unique((e["key"] for e in item["entities"]), label + " entities")
        for raw in item["entities"]:
            entity = entities[raw["key"]]
            spans(raw["evidence"], authored=True)
            spans(raw["identity_evidence"], authored=True)
            if not any(entity.surface_text in s.quote for s in entity.evidence):
                raise ValueError(f"{label}: 实体 surface_text 没有原文提及")
            if entity.scope == "case" and entity.case_anchor_post_id not in cases:
                raise ValueError(f"{label}: 局部实体引用未知案例")
        unique((r["key"] for r in item["relations"]), label + " relations")
        claims = {r["key"]: Claim.model_validate(r) for r in item["relations"]}
        for raw in item["relations"]:
            claim = claims[raw["key"]]
            if claim.subject not in entities or (
                claim.object is not None and claim.object not in entities
            ):
                raise ValueError(f"{label}: 主张引用不存在的实体")
            if claim.case_anchor_post_id is not None and claim.case_anchor_post_id not in cases:
                raise ValueError(f"{label}: 主张引用不存在的案例")
            for key in (claim.subject, claim.object):
                if (
                    key
                    and entities[key].scope == "case"
                    and (entities[key].case_anchor_post_id != claim.case_anchor_post_id)
                ):
                    raise ValueError(f"{label}: 主张混淆了局部实体的案例归属")
            if claim.act == "question" and claim.assertion != "uncertain":
                raise ValueError(f"{label}: 提问不能标为肯定事实")
            spans(raw["evidence"], authored=True)
            kinds[claim.kind] += 1
            acts[claim.act] += 1
        unique((e["key"] for e in item["evaluations"]), label + " evaluations")
        for raw in item["evaluations"]:
            evaluation = Evaluation.model_validate(raw)
            if evaluation.case_anchor_post_id not in cases:
                raise ValueError(f"{label}: 反馈引用不存在的案例")
            for target in evaluation.targets:
                if target not in claims or (
                    claims[target].case_anchor_post_id != evaluation.case_anchor_post_id
                    or claims[target].act != "recommendation"
                ):
                    raise ValueError(f"{label}: 反馈目标不是同案例中的明确建议")
            spans(raw["evidence"], authored=True)
        unique((e["id"] for e in item["exclusions"]), label + " exclusions")
        for raw in item["exclusions"]:
            if not raw["description"] or not raw["reason"]:
                raise ValueError(f"{label}: 排除项必须说明边界和理由")
            spans(raw["evidence"])
        if data["status"] == "human_reviewed" and (
            item["review"]["status"] != "accepted" or not item["review"]["reviewer"]
        ):
            raise ValueError(f"{label}: 尚无逐主题人工确认记录")
        for field in ("cases", "entities", "relations", "evaluations", "exclusions"):
            counts[field] += len(item[field])
    if dict(forums) != data["selection"]["forums"]:
        raise ValueError("论坛配额与选择记录不符")
    if data["status"] == "human_reviewed" and not data["annotation_provenance"]["human_reviewed"]:
        raise ValueError("已审核状态与来源记录不一致")
    return dict(
        status=data["status"],
        counts=dict(counts),
        forums=dict(forums),
        claim_kinds=dict(kinds),
        claim_acts=dict(acts),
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
    parts = [
        """<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>论坛实体 / 关系 Golden 集 v1 · 待复核</title>
<style>
:root{font:16px/1.65 system-ui,sans-serif;color:#243443;background:#f5f7fa}
body{max-width:1360px;margin:auto;padding:24px}h1{font-size:1.8rem}h2{font-size:1.4rem}
h3{margin:24px 0 10px}a{color:#056292}button,input,select,textarea{font:inherit}
button{cursor:pointer;background:#165f87;color:white;border:0;border-radius:5px;padding:8px 14px}
nav,.toolbar{display:flex;gap:10px;flex-wrap:wrap;align-items:center}
.toolbar{position:sticky;top:0;background:#eaf1f8;padding:12px;z-index:1;border:1px solid #ccd9e5}
.toolbar input{flex:1;min-width:220px;padding:7px}.toolbar small{width:100%}
section{background:white;margin:24px 0;border:1px solid #d5dee8;padding:24px;border-radius:8px}
table{border-collapse:collapse;width:100%;margin:12px 0}
td,th{border:1px solid #d5dee8;padding:10px;text-align:left;vertical-align:top}
th{background:#edf3f8}
blockquote{margin:7px 0;padding:8px 12px;border-left:3px solid #8bb6ce;
background:#f5f9fc;white-space:pre-wrap;overflow-wrap:anywhere}
code{background:#eef2f6;padding:2px 4px;overflow-wrap:anywhere}
pre{white-space:pre-wrap;overflow-wrap:anywhere;background:#f7f8fa;padding:14px}
.muted{color:#576c7e;font-size:.9rem}
.badge{display:inline-block;background:#fff0c9;padding:2px 9px;border-radius:4px}
.decision{display:grid;gap:6px;min-width:150px}
.decision textarea{width:100%;box-sizing:border-box;min-height:60px;font-size:.9rem}
.scroll{overflow:auto}.post{border-top:1px solid #ddd;padding-top:16px;scroll-margin-top:130px}
.post:target{outline:3px solid #e5aa2a}.review-unit[data-verdict="accept"]{background:#f1faf3}
.review-unit[data-verdict="change"],.review-unit[data-verdict="remove"]{background:#fff5e9}
.metrics{display:flex;gap:8px;flex-wrap:wrap}.metrics span{background:#edf3f8;padding:5px 10px}
@media(max-width:700px){body{padding:10px}section{padding:12px}td,th{padding:7px}.toolbar{position:static}h1{font-size:1.4rem}}
@media print{.toolbar,.decision{display:none}section{break-before:page}details>div{display:block}}
</style><body><h1>论坛实体 / 关系 Golden 集 v1</h1>
<p><span class="badge">assistant_draft · 待人工复核</span> 10 个完整主题，ArduPilot / PX4 各 5 个。
标注依据冻结原帖；没有用待测模型的抽取结果生成答案，没有调用外部模型或修改数据库。</p>"""
    ]
    counts = summary["counts"]
    parts.append(
        '<div class="metrics">'
        + "".join(
            f"<span>{esc(label)} <b>{counts[key]}</b></span>"
            for key, label in (
                ("posts", "可见帖子"),
                ("cases", "独立案例"),
                ("entities", "实体"),
                ("relations", "主张合计"),
                ("evaluations", "反馈"),
                ("exclusions", "排除边界"),
            )
        )
        + "</div>"
    )
    parts.append(
        "<p>主张类型："
        + esc(summary["claim_kinds"])
        + "。实体→实体关系和状态、属性、操作建议分开标注；问题和假设只留原生讨论层。"
        "本集是目的抽样的待审核草稿，不能据此报告全论坛质量或已确认 golden 分数。</p>"
    )
    parts.append(
        f'<p class="muted">数据集 SHA-256：<code>{esc(dataset_hash)}</code><br>'
        f'来源集合指纹：<code>{esc(data["source_set_hash"])}</code></p>'
    )
    parts.append(
        "<details><summary>标注口径与复核方法</summary><ol>"
        + "".join(f"<li>{esc(s)}</li>" for s in data["guidelines"])
        + "</ol><p>可直接修改 JSON 标准答案，也可在本页逐项选择保留、修改或删除，并填写备注；"
        "漏标请写入主题级备注。点击“导出复核意见”保存 JSON。导出的意见不会自动修改标准答案。"
        "本页不联网；若浏览器允许本地存储，会按数据集指纹保存进度，请定期导出备份。</p></details>"
    )
    parts.append(
        '<div class="toolbar"><input id="search" aria-label="筛选主题" '
        'placeholder="筛选：ID、标题、型号、作者、原文…">'
        '<button id="export">导出复核意见</button><button id="expand">展开全部原文</button>'
        '<span id="progress"></span><small id="storage-status" role="status"></small></div>'
    )
    parts.append(
        "<nav>"
        + "".join(
            f'<a href="#{esc(i["id"])}">{esc(i["id"])} · {i["source"]["material"]["topic_id"]}</a>'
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
            'placeholder="修改意见 / 漏标补充"></textarea></div>'
        )

    for item in data["items"]:
        cid = item["id"]
        m = item["source"]["material"]
        posts = {p["id"]: p for p in m["posts"]}
        entities = {e["key"]: e for e in item["entities"]}

        def proof(rows, posts=posts, cid=cid):
            result = []
            for s in rows:
                p = posts[s["post_id"]]
                result.append(
                    f'<div class="muted"><a href="#{cid}-p{p["id"]}" class="source-link">'
                    f'#{p["number"]} · {esc(p["author"])} · [{s["start"]}, {s["end"]})</a> '
                    f'<a href="{esc(p["url"])}" target="_blank" '
                    'rel="noreferrer">论坛原帖 ↗</a></div>'
                    f'<blockquote>{esc(s["quote"])}</blockquote>'
                )
            return "".join(result)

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

        def name(key, entities=entities):
            return esc(entities[key]["canonical_name"]) + f" <code>{esc(key)}</code>"

        parts.append(
            f'<section id="{cid}" class="item"><h2>{cid} · {esc(m["title"])}</h2>'
            f'<p><b>{esc(m["forum"])} / {m["topic_id"]}</b> · '
            f'<a href="{esc(m["url"])}" target="_blank" rel="noreferrer">主题原链接 ↗</a> · '
            f'{len(m["posts"])} 个可见帖子</p><p class="muted">content_item_id：'
            f'<code>{esc(m["content_item_id"])}</code></p>'
        )
        parts.append(
            '<div class="review-unit"><b>主题级确认 / 漏标补充</b>'
            + control(cid + ".item")
            + "</div>"
        )
        parts.append(
            "<h3>入选判断</h3><p>技术相关：是；入图价值：是。"
            + esc(item["assessment"]["reason"])
            + "</p>"
            + proof(item["assessment"]["supporting_spans"])
        )
        parts.append(
            "<ul>" + "".join(f"<li>{esc(n)}</li>" for n in item["annotation_notes"]) + "</ul>"
        )
        parts.append(
            "<h3>案例与条件</h3>"
            + table(
                ["案例锚点", "描述与适用条件", "原文依据"],
                [
                    row(
                        f'case.{c["anchor_post_id"]}',
                        [
                            f'#{posts[c["anchor_post_id"]]["number"]} · '
                            f'{esc(posts[c["anchor_post_id"]]["author"])}',
                            esc(c["description"])
                            + "<pre>"
                            + esc(json.dumps(c["conditions"], ensure_ascii=False, indent=2))
                            + "</pre>",
                            proof(c["evidence"]),
                        ],
                    )
                    for c in item["cases"]
                ],
            )
        )
        parts.append(
            "<h3>实体</h3>"
            + table(
                ["ID / 实体", "类型与范围", "原文提及及身份依据"],
                [
                    row(
                        f'entity.{e["key"]}',
                        [
                            name(e["key"]),
                            esc(e["entity_type"])
                            + "<br>"
                            + esc(e["scope"])
                            + (
                                f' · 案例 #{posts[e["case_anchor_post_id"]]["number"]}'
                                if e["case_anchor_post_id"]
                                else ""
                            ),
                            "<p>surface_text：<code>"
                            + esc(e["surface_text"])
                            + "</code></p>"
                            + proof(e["evidence"]),
                        ],
                    )
                    for e in item["entities"]
                ],
            )
        )
        parts.append(
            "<h3>关系 / 状态 / 操作建议</h3>"
            + table(
                ["ID / 类型 / 断言", "标准答案及条件", "原文证据"],
                [
                    row(
                        f'relation.{r["key"]}',
                        [
                            f'<code>{esc(r["key"])}</code><br>{esc(r["kind"])}<br>'
                            f'{esc(r["act"])} / {esc(r["assertion"])}<br>'
                            + (
                                "仅原生讨论层"
                                if r["act"] in {"question", "hypothesis"}
                                else "保留主张语气及案例范围"
                            ),
                            name(r["subject"])
                            + " → <b>"
                            + esc(r["predicate"])
                            + "</b> → "
                            + (name(r["object"]) if r["object"] else esc(r["value"]))
                            + (
                                "<p>attribute：" + esc(r["attribute"]) + "</p>"
                                if r["attribute"]
                                else ""
                            )
                            + (
                                f'<p>案例 #{posts[r["case_anchor_post_id"]]["number"]}</p>'
                                if r["case_anchor_post_id"]
                                else ""
                            )
                            + "<pre>"
                            + esc(json.dumps(r["qualifiers"], ensure_ascii=False, indent=2))
                            + "</pre>",
                            proof(r["evidence"]),
                        ],
                    )
                    for r in item["relations"]
                ],
            )
        )
        parts.append("<h3>结果反馈</h3>")
        if item["evaluations"]:
            parts.append(
                table(
                    ["ID / 结果", "建议目标及范围", "反馈原文"],
                    [
                        row(
                            f'evaluation.{e["key"]}',
                            [
                                f'<code>{esc(e["key"])}</code><br>{esc(e["outcome"])}',
                                f'案例 #{posts[e["case_anchor_post_id"]]["number"]}<br>targets：'
                                + esc(e["targets"])
                                + "<br>联合操作："
                                + esc(e["combined_operations"])
                                + (
                                    "<p>无当前可见材料中的明确建议目标；保留自述结果，不反造建议。</p>"
                                    if not e["targets"]
                                    else ""
                                ),
                                proof(e["evidence"]),
                            ],
                        )
                        for e in item["evaluations"]
                    ],
                )
            )
        else:
            parts.append("<p>没有符合条件的明确操作结果反馈。</p>")
        parts.append(
            "<h3>不应标出的内容与边界</h3>"
            + table(
                ["排除项", "理由", "原文依据"],
                [
                    row(
                        f'exclusion.{n["id"]}',
                        [esc(n["description"]), esc(n["reason"]), proof(n["evidence"])],
                    )
                    for n in item["exclusions"]
                ],
            )
        )
        parts.append(
            '<details class="transcript"><summary>完整冻结原文（全部可见帖子）</summary><div>'
        )
        for p in m["posts"]:
            parts.append(
                f'<article class="post" id="{cid}-p{p["id"]}">'
                f'<h3>#{p["number"]} · {esc(p["author"])}</h3>'
                f'<p class="muted">post_id={p["id"]} · reply_to={esc(p["reply_to"])} · '
                f'accepted={esc(p["accepted"])} · version={esc(p["version"])} · '
                f'updated_at={esc(p["updated_at"])} · '
                f'<a href="{esc(p["url"])}" target="_blank" rel="noreferrer">论坛原帖 ↗</a></p>'
                f'<pre>{esc(p["text"])}</pre></article>'
            )
        parts.append("</div></details></section>")
    parts.append(REVIEW_JS.replace("__DATASET_HASH__", dataset_hash))
    parts.append("</body></html>")
    return "\n".join(parts)


REVIEW_JS = """<script>
(() => {
  'use strict';
  const datasetHash = '__DATASET_HASH__';
  const storageKey = 'forum-gold-review:' + datasetHash;
  const controls = [...document.querySelectorAll('[data-review]')];
  const progress = document.getElementById('progress');
  const storageStatus = document.getElementById('storage-status');
  function collect() {
    return Object.fromEntries(controls.map(el => [el.dataset.review, {
      decision: el.querySelector('select').value, notes: el.querySelector('textarea').value
    }]));
  }
  function update() {
    let completed = 0;
    for (const el of controls) {
      const decision = el.querySelector('select').value;
      el.closest('.review-unit').dataset.verdict = decision;
      if (decision !== 'pending') completed++;
    }
    progress.textContent = `已复核 ${completed} / ${controls.length}`;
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
    storageStatus.textContent = '复核意见保存在本机浏览器；导出 JSON 后可交回继续修订。';
  } catch (_) {
    storageStatus.textContent = '浏览器未允许本地存储，请使用导出按钮保存复核意见。';
  }
  for (const el of controls) el.addEventListener('input', () => {
    update();
    try { localStorage.setItem(storageKey, JSON.stringify(collect())); }
    catch (_) { storageStatus.textContent = '本地保存失败，请导出复核意见。'; }
  });
  update();
  document.getElementById('export').addEventListener('click', () => {
    const data = {version: 'forum-gold-review-v1', dataset_version: 'forum-gold-v1',
      dataset_sha256: datasetHash, exported_at: new Date().toISOString(),
      note: '人工意见草稿；不会自动修改答案或将数据集标为 human_reviewed', reviews: collect()};
    const blob = new Blob([JSON.stringify(data, null, 2) + '\\n'], {type:'application/json'});
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a'); a.href = url; a.download = 'forum-gold-v1-review.json';
    a.click(); setTimeout(() => URL.revokeObjectURL(url), 1000);
  });
  document.getElementById('search').addEventListener('input', event => {
    const term = event.target.value.trim().toLowerCase();
    for (const el of document.querySelectorAll('.item')) {
      el.hidden = !el.textContent.toLowerCase().includes(term);
    }
  });
  document.getElementById('expand').addEventListener('click', () => {
    for (const el of document.querySelectorAll('.transcript')) el.open = true;
  });
  for (const link of document.querySelectorAll('.source-link')) {
    link.addEventListener('click', () => {
    const target = document.getElementById(link.hash.slice(1));
    target.closest('details').open = true;
    });
  }
  if (location.hash) {
    const target = document.getElementById(location.hash.slice(1));
    const details = target && target.closest('details');
    if (details) details.open = true;
  }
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
