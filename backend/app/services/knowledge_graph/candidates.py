"""Automatic cross-source candidate generation: Blocking + Vector + Lexical/Acronym recall."""

from __future__ import annotations

import json
import math
import re
from collections import defaultdict
from dataclasses import dataclass
from functools import lru_cache
from hashlib import sha256
from pathlib import Path
from typing import Protocol

import numpy as np
from opencc import OpenCC

from .alignment import Alignment
from .schema import Publication, normalized
from .semantic import scope_kind

DEFAULT_TOP_K = 5
DEFAULT_MIN_COSINE = 0.60
DEFAULT_LEXICAL_TOP_K = 3
DEFAULT_LEXICAL_MIN_COSINE = 0.35

# Universal bilingual UAV hardware/flight-control concept glossary (not tied to any model).
_BILINGUAL_CONCEPTS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("c:gimbal", ("gimbal", "云台")),
    ("c:propeller", ("propeller", "propellers", "prop", "props", "螺旋桨", "桨叶")),
    ("c:rc", ("rc", "remote controller", "remote control", "controller", "遥控器")),
    ("c:stick", ("stick", "sticks", "control stick", "control sticks", "joystick", "摇杆")),
    ("c:dial", ("dial", "wheel", "拨轮", "滚轮")),
    ("c:motor", ("motor", "motors", "电机", "马达")),
    ("c:arm", ("arm", "arms", "机臂")),
    ("c:battery", ("battery", "batteries", "电池")),
    ("c:charger", ("charger", "charging hub", "充电器", "充电管家")),
    ("c:power_btn", ("power button", "power switch", "电源按键", "电源开关", "电池开关")),
    ("c:indicator", ("indicator", "led", "指示灯")),
    ("c:cable", ("cable", "cord", "连接线", "转接线", "数据线")),
    ("c:camera", ("camera", "相机", "摄像头")),
    ("c:lens", ("lens", "镜头")),
    ("c:sensor", ("sensor", "sensors", "传感器", "感光元件")),
    ("c:lidar", ("lidar", "激光雷达", "雷射雷达")),
    ("c:compass", ("compass", "magnetometer", "指南针", "磁力计")),
    ("c:antenna", ("antenna", "antennas", "天线")),
    ("c:clamp", ("clamp", "holder", "mount", "支架")),
    ("c:protector", ("protector", "cover", "guard", "保护罩", "罩")),
    ("c:hyperlapse", ("hyperlapse", "timelapse", "延时摄影", "延时")),
    ("c:waypoint", ("waypoint", "waypoints", "航点", "航点飞行")),
    ("c:rth", ("rth", "return to home", "返航")),
    ("c:obstacle", ("obstacle", "避障")),
    ("c:fc", ("fc", "flight controller", "autopilot", "飞控")),
    ("c:esc", ("esc", "electronic speed controller", "电调")),
    ("c:shadow", ("shadow", "投影")),
    ("c:landing_gear", ("landing gear", "起落架")),
    ("c:gps", ("gps", "gnss")),
    ("c:fpv_goggles", ("goggles", "飞行眼镜")),
)


@lru_cache(maxsize=1)
def _load_bilingual_index() -> tuple[tuple[str, tuple[str, ...]], ...]:
    items: list[tuple[str, tuple[str, ...]]] = list(_BILINGUAL_CONCEPTS)
    terms_path = Path(__file__).resolve().parent.parent / "video_graph" / "terms.json"
    if terms_path.is_file():
        try:
            rows = json.loads(terms_path.read_text(encoding="utf-8"))
            for idx, row in enumerate(rows):
                aliases = [row.get("name", ""), *(row.get("aliases") or [])]
                cleaned = tuple(
                    dict.fromkeys(norm_simplified(a) for a in aliases if isinstance(a, str) and a.strip())
                )
                if len(cleaned) >= 2:
                    items.append((f"term:{idx}", cleaned))
        except (OSError, ValueError):
            pass
    return tuple(items)

ISOLATED_TYPES = frozenset({"organization", "country", "location", "person"})
HARDWARE_TYPES = frozenset({"product", "product_family", "component"})
NON_HARDWARE_TYPES = frozenset({"fault", "method", "protocol", "data"})

_LEXICAL_STOPWORDS = frozenset(
    {
        "the",
        "and",
        "for",
        "with",
        "from",
        "that",
        "this",
        "drone",
        "drones",
        "aircraft",
        "system",
        "mode",
        "function",
        "module",
        "unit",
        "button",
        "switch",
        "indicator",
        "sensor",
        "sensors",
        "battery",
        "batteries",
        "cable",
        "pro",
        "air",
        "mini",
        "dji",
        "parrot",
        "系统",
        "功能",
        "模式",
        "模块",
        "按键",
        "按钮",
        "开关",
        "指示灯",
        "传感器",
        "电池",
        "飞行器",
        "无人机",
        "遥控器",
    }
)

_TOKEN_RE = re.compile(r"[a-z0-9]+|[\u4e00-\u9fff]{2,}")
_ENGLISH_WORD_RE = re.compile(r"[a-z0-9]+")
_HYPHEN_CODE_RE = re.compile(r"\b([a-z0-9]+(?:-[a-z0-9]+)+)\b")


@lru_cache(maxsize=1)
def _t2s() -> OpenCC:
    return OpenCC("t2s")


def simplify_chinese(text: str) -> str:
    return _t2s().convert(text or "")


def norm_simplified(text: str) -> str:
    return normalized(simplify_chinese(text))


def strip_model_prefix(name: str, model: str) -> str:
    if not model:
        return name
    n = name.strip()
    m = model.strip()
    if n.casefold().startswith((m + " ").casefold()):
        return n[len(m) + 1 :].strip()
    return n


class BatchEmbedder(Protocol):
    @property
    def model_name(self) -> str: ...

    def embed_batch(self, texts: list[str]) -> list[list[float]]: ...


class CachedEmbedder:
    """Disk-backed unit-normalized embedding cache keyed by model name and text hash."""

    def __init__(
        self,
        service: BatchEmbedder | None,
        cache_dir: Path | None = None,
        *,
        model_name: str | None = None,
        cache_only: bool = False,
    ) -> None:
        self._service = service
        self.model_name = model_name or (service.model_name if service is not None else "unknown")
        self._cache_only = cache_only
        self._cache_path: Path | None = None
        self._vectors: dict[str, list[float]] = {}
        self.cache_hits = 0
        self.api_calls = 0
        self.embedded_texts = 0
        if cache_dir is not None:
            cache_dir.mkdir(parents=True, exist_ok=True)
            slug = re.sub(r"[^a-zA-Z0-9._-]+", "_", self.model_name)
            self._cache_path = cache_dir / f"{slug}.jsonl"
            if self._cache_path.is_file():
                for line in self._cache_path.read_text(encoding="utf-8").splitlines():
                    if not line.strip():
                        continue
                    row = json.loads(line)
                    h, vec = row.get("h"), row.get("v")
                    if isinstance(h, str) and isinstance(vec, list):
                        self._vectors[h] = vec

    @staticmethod
    def _unit(vec: list[float]) -> list[float]:
        norm = math.sqrt(sum(x * x for x in vec))
        if norm <= 0:
            return vec
        return [x / norm for x in vec]

    def embed_texts(self, texts: list[str]) -> dict[str, np.ndarray]:
        unique = list(dict.fromkeys(texts))
        missing: list[tuple[str, str]] = []
        result: dict[str, np.ndarray] = {}
        for text in unique:
            h = sha256(f"{self.model_name}\0{text}".encode()).hexdigest()
            cached = self._vectors.get(h)
            if cached is not None:
                self.cache_hits += 1
                result[text] = np.asarray(cached, dtype=np.float32)
            else:
                missing.append((text, h))

        if missing:
            if self._cache_only or self._service is None:
                raise ValueError(
                    f"缺少 {len(missing)} 条离线向量缓存（model={self.model_name}），"
                    "请去掉 --cache-only 联网生成缓存"
                )
            raw_vectors = self._service.embed_batch([t for t, _ in missing])
            self.api_calls += 1
            self.embedded_texts += len(missing)
            appended_lines: list[str] = []
            for (text, h), vec in zip(missing, raw_vectors, strict=True):
                unit = self._unit(vec)
                self._vectors[h] = unit
                result[text] = np.asarray(unit, dtype=np.float32)
                appended_lines.append(
                    json.dumps({"h": h, "t": text, "v": unit}, ensure_ascii=False)
                )
            if self._cache_path is not None and appended_lines:
                with self._cache_path.open("a", encoding="utf-8") as fh:
                    fh.write("\n".join(appended_lines) + "\n")
        return result


@dataclass(frozen=True)
class EntityNode:
    ref: str
    source_id: str
    source_type: str
    external_id: str
    original_id: str
    canonical_id: str
    name: str
    normalized_name: str
    entity_type: str
    scope: str
    scope_kind: str
    model: str
    pub_models: frozenset[str]
    pub_title_norm: str


@dataclass(frozen=True)
class GeneratedCandidate:
    left_ref: str
    right_ref: str
    left_id: str
    right_id: str
    model: str
    cosine: float | None
    channels: tuple[str, ...]


@dataclass(frozen=True)
class CandidateGenerationStats:
    total_entities: int
    unique_nodes: int
    cartesian_pairs: int
    blocked_pairs: int
    vector_pairs: int
    lexical_pairs: int
    total_candidates: int
    reduction_ratio: float
    embed_unique_texts: int
    embed_cache_hits: int
    embed_api_calls: int


def compatible_types(t1: str, t2: str) -> bool:
    if t1 == t2:
        return True
    if t1 in ISOLATED_TYPES or t2 in ISOLATED_TYPES:
        return False
    if (t1 in HARDWARE_TYPES and t2 in NON_HARDWARE_TYPES) or (
        t2 in HARDWARE_TYPES and t1 in NON_HARDWARE_TYPES
    ):
        return False
    return True


def _extract_model_from_scope(scope: str) -> str:
    if scope.startswith("v2:product:"):
        return scope.removeprefix("v2:product:").strip()
    return ""


def _build_nodes(
    publications: list[Publication],
    v1_changes: dict[str, Alignment] | None = None,
) -> tuple[list[EntityNode], set[str]]:
    changes = v1_changes or {}
    known_models: set[str] = set()
    for pub in publications:
        if pub.metadata.get("model"):
            known_models.add(norm_simplified(str(pub.metadata["model"])))
        for ent in pub.entities:
            m = _extract_model_from_scope(ent.scope)
            if m:
                known_models.add(norm_simplified(m))

    nodes: list[EntityNode] = []
    for pub in publications:
        title_norm = norm_simplified(pub.title)
        pub_models: set[str] = set()
        if pub.metadata.get("model"):
            pub_models.add(norm_simplified(str(pub.metadata["model"])))
        for ent in pub.entities:
            en = norm_simplified(ent.name)
            if ent.entity_type == "product":
                pub_models.add(en)
            m = _extract_model_from_scope(ent.scope)
            if m:
                pub_models.add(norm_simplified(m))
        for km in known_models:
            if km and km in title_norm:
                pub_models.add(km)
        frozen_pub_models = frozenset(pub_models)
        doc_model = str(pub.metadata.get("model") or "")

        for idx, ent in enumerate(pub.entities):
            ref = f"{pub.source_id}/{pub.native_build_id}/entity/{idx}"
            canon = changes[ent.id].target_id if ent.id in changes else ent.id
            skind = scope_kind(ent.scope)
            ent_model = _extract_model_from_scope(ent.scope) or (
                doc_model if pub.source_type == "document" else ""
            )
            nodes.append(
                EntityNode(
                    ref=ref,
                    source_id=pub.source_id,
                    source_type=pub.source_type,
                    external_id=pub.external_id,
                    original_id=ent.id,
                    canonical_id=canon,
                    name=ent.name,
                    normalized_name=norm_simplified(ent.name),
                    entity_type=ent.entity_type,
                    scope=ent.scope,
                    scope_kind=skind,
                    model=ent_model,
                    pub_models=frozen_pub_models,
                    pub_title_norm=title_norm,
                )
            )
    return nodes, known_models


def _mentions_competing_model(entity_norm: str, target_model_norm: str, known_models: set[str]) -> bool:
    if target_model_norm in entity_norm:
        return False
    for other in known_models:
        if not other or other == target_model_norm:
            continue
        if other in target_model_norm or target_model_norm in other:
            continue
        if other in entity_norm:
            return True
    return False


def _block_model(a: EntityNode, b: EntityNode, known_models: set[str]) -> tuple[bool, str]:
    """Check whether cross-source pair (a, b) passes type + model-scope blocking."""
    if a.source_type == b.source_type or a.canonical_id == b.canonical_id:
        return False, ""
    if not compatible_types(a.entity_type, b.entity_type):
        return False, ""

    # Product-scoped document part must pair with a source mentioning that model.
    if b.scope_kind == "product" and b.model:
        m_norm = norm_simplified(b.model)
        if m_norm not in a.pub_models and m_norm not in a.normalized_name:
            return False, ""
        if _mentions_competing_model(a.normalized_name, m_norm, known_models):
            return False, ""
        return True, b.model
    if a.scope_kind == "product" and a.model:
        m_norm = norm_simplified(a.model)
        if m_norm not in b.pub_models and m_norm not in b.normalized_name:
            return False, ""
        if _mentions_competing_model(b.normalized_name, m_norm, known_models):
            return False, ""
        return True, a.model

    shared_model = b.model or a.model
    return True, shared_model


def _bilingual_concepts(norm: str) -> set[str]:
    found: set[str] = set()
    words = set(_ENGLISH_WORD_RE.findall(norm))
    for cid, phrases in _load_bilingual_index():
        for phrase in phrases:
            if phrase.isascii():
                if " " in phrase:
                    if phrase in norm:
                        found.add(cid)
                        break
                elif phrase in words:
                    found.add(cid)
                    break
            elif phrase in norm:
                found.add(cid)
                break
    return found


def _lexical_features(text: str) -> tuple[str, str, set[str], set[str], set[str]]:
    """Return (simplified_norm, compact_alnum, distinctive_tokens, acronyms, bilingual_concepts)."""
    norm = norm_simplified(text)
    compact = re.sub(r"[\W_]+", "", norm)
    tokens = {
        tok
        for tok in _TOKEN_RE.findall(norm)
        if len(tok) >= 2 and tok not in _LEXICAL_STOPWORDS
    }
    for hyphen_code in _HYPHEN_CODE_RE.findall(norm):
        joined = hyphen_code.replace("-", "")
        if len(joined) >= 3 and joined not in _LEXICAL_STOPWORDS:
            tokens.add(joined)
    words = _ENGLISH_WORD_RE.findall(norm)
    acronyms: set[str] = set()
    if 2 <= len(words) <= 6:
        initials = "".join(w[0] for w in words if w and w[0].isalpha())
        if 2 <= len(initials) <= 6:
            acronyms.add(initials)
    if len(words) == 1 and 2 <= len(words[0]) <= 5 and words[0].isalpha():
        acronyms.add(words[0])
    concepts = _bilingual_concepts(norm)
    return norm, compact, tokens, acronyms, concepts


def _lexical_score(
    f1: tuple[str, str, set[str], set[str], set[str]],
    f2: tuple[str, str, set[str], set[str], set[str]],
) -> float:
    n1, c1, t1, a1, g1 = f1
    n2, c2, t2, a2, g2 = f2
    if n1 and n1 == n2:
        return 1.0
    if len(c1) >= 2 and c1 == c2:
        return 0.98
    if a1 and a2 and (a1 & a2):
        # Match acronym against multi-word expansion or identical short acronym.
        if (len(n1.split()) >= 2) != (len(n2.split()) >= 2):
            return 0.90
    best = 0.0
    if g1 and g2:
        shared_c = g1 & g2
        if shared_c:
            # Prefer exact concept set match (e.g. gimbal<->云台) over partial overlap.
            c_jacc = len(shared_c) / len(g1 | g2)
            best = max(best, 0.65 + 0.30 * c_jacc)
    shared = t1 & t2
    if shared:
        jaccard = len(shared) / len(t1 | t2)
        if any(len(tok) >= 3 or not tok.isascii() for tok in shared) and jaccard >= 0.25:
            best = max(best, 0.5 + 0.4 * jaccard)
    return best


def _source_pair_order(st1: str, st2: str) -> tuple[str, str]:
    rank = {"video": 0, "document": 1, "forum": 2}
    return (st1, st2) if rank.get(st1, 9) <= rank.get(st2, 9) else (st2, st1)


def generate_candidates(
    publications: list[Publication],
    *,
    v1_changes: dict[str, Alignment] | None = None,
    embedder: CachedEmbedder | None = None,
    top_k: int = DEFAULT_TOP_K,
    min_cosine: float = DEFAULT_MIN_COSINE,
    lexical_top_k: int = DEFAULT_LEXICAL_TOP_K,
) -> tuple[list[GeneratedCandidate], CandidateGenerationStats]:
    """Generate cross-source candidate entity pairs via Blocking + Vector + Lexical retrieval."""
    nodes, known_models = _build_nodes(publications, v1_changes)
    by_source_type: dict[str, list[EntityNode]] = defaultdict(list)
    for node in nodes:
        by_source_type[node.source_type].append(node)

    source_types = sorted(by_source_type)
    cartesian_pairs = 0
    blocked_pairs = 0

    # Collapse per (source_type, canonical_id, stripped_name_key, model) for fast retrieval,
    # while preserving exact member EntityNodes to emit concrete ref pairs.
    # For vector/lexical comparison, group nodes by (source_type, canonical_id, model, scope_kind, entity_type, normalized_name, pub_models).
    unique_buckets: dict[
        tuple[str, str, str, str, str, str, frozenset[str]], list[EntityNode]
    ] = defaultdict(list)
    for node in nodes:
        key = (
            node.source_type,
            node.canonical_id,
            node.model,
            node.scope_kind,
            node.entity_type,
            node.normalized_name,
            node.pub_models,
        )
        unique_buckets[key].append(node)

    rep_by_st: dict[str, list[tuple[EntityNode, list[EntityNode]]]] = defaultdict(list)
    for members in unique_buckets.values():
        rep_by_st[members[0].source_type].append((members[0], members))

    # Prepare embedding texts for all unique representations (both raw simplified & model-stripped).
    embed_text_set: set[str] = set()
    for members in unique_buckets.values():
        rep = members[0]
        embed_text_set.add(simplify_chinese(rep.name))
        if rep.model:
            embed_text_set.add(simplify_chinese(strip_model_prefix(rep.name, rep.model)))
        for km in known_models:
            if rep.normalized_name.startswith(km + " "):
                embed_text_set.add(simplify_chinese(rep.name[len(km) + 1 :].strip()))

    vectors: dict[str, np.ndarray] = {}
    if embedder is not None and embed_text_set:
        vectors = embedder.embed_texts(sorted(embed_text_set))

    # Store merged candidate hits keyed by unique canonical pair (left_id, right_id) -> metadata
    cartesian_canonical_pairs: set[tuple[str, str]] = set()
    blocked_canonical_pairs: set[tuple[str, str]] = set()
    vector_canonical_pairs: set[tuple[str, str]] = set()
    lexical_canonical_pairs: set[tuple[str, str]] = set()
    pair_info: dict[tuple[str, str], tuple[str, float | None, set[str], EntityNode, EntityNode]] = {}

    for i_st in range(len(source_types)):
        for j_st in range(i_st + 1, len(source_types)):
            st_left, st_right = _source_pair_order(source_types[i_st], source_types[j_st])
            left_reps = rep_by_st[st_left]
            right_reps = rep_by_st[st_right]
            if not left_reps or not right_reps:
                continue

            # Compute cross-source canonical Cartesian & blocked pair sets.
            # Also track valid (i, j) representation indices and their shared model.
            valid_mask = np.zeros((len(left_reps), len(right_reps)), dtype=bool)
            pair_models: dict[tuple[int, int], str] = {}
            for i, (la, _) in enumerate(left_reps):
                for j, (rb, _) in enumerate(right_reps):
                    if la.canonical_id == rb.canonical_id:
                        continue
                    cpair = (la.canonical_id, rb.canonical_id)
                    cartesian_canonical_pairs.add(cpair)
                    ok, shared_model = _block_model(la, rb, known_models)
                    if ok:
                        blocked_canonical_pairs.add(cpair)
                        valid_mask[i, j] = True
                        pair_models[(i, j)] = shared_model

            if not valid_mask.any():
                continue

            # Precompute lexical features per representation (using model-stripped text when available).
            def text_for(rep: EntityNode, model: str) -> str:
                return simplify_chinese(strip_model_prefix(rep.name, model))

            # Vector channel: group by shared model so model prefixes are stripped symmetrically!
            models_present = sorted(set(pair_models.values()))
            vec_hits: dict[tuple[int, int], float] = {}
            pair_cos: dict[tuple[int, int], float] = {}
            if vectors:
                for shared_model in models_present:
                    sub_i = sorted({i for (i, j), m in pair_models.items() if m == shared_model})
                    sub_j = sorted({j for (i, j), m in pair_models.items() if m == shared_model})
                    if not sub_i or not sub_j:
                        continue
                    mat_l = np.stack(
                        [vectors[text_for(left_reps[i][0], shared_model)] for i in sub_i]
                    )
                    mat_r = np.stack(
                        [vectors[text_for(right_reps[j][0], shared_model)] for j in sub_j]
                    )
                    sims = mat_l @ mat_r.T
                    # Mask out pairs not belonging to this shared_model block.
                    sub_mask = np.zeros((len(sub_i), len(sub_j)), dtype=bool)
                    for li, i in enumerate(sub_i):
                        for rj, j in enumerate(sub_j):
                            if pair_models.get((i, j)) == shared_model:
                                sub_mask[li, rj] = True
                                pair_cos[(i, j)] = float(sims[li, rj])
                    masked = np.where(sub_mask, sims, -2.0)

                    # Left -> Right Top-K
                    k_r = min(top_k, len(sub_j))
                    for li, i in enumerate(sub_i):
                        row = masked[li]
                        if k_r < len(sub_j):
                            top_idx = np.argpartition(row, -k_r)[-k_r:]
                        else:
                            top_idx = np.arange(len(sub_j))
                        for rj in top_idx:
                            score = float(row[rj])
                            if score >= min_cosine:
                                key = (i, sub_j[int(rj)])
                                vec_hits[key] = max(vec_hits.get(key, -1.0), score)

                    # Right -> Left Top-K (symmetric)
                    k_l = min(top_k, len(sub_i))
                    for rj, j in enumerate(sub_j):
                        col = masked[:, rj]
                        if k_l < len(sub_i):
                            top_idx = np.argpartition(col, -k_l)[-k_l:]
                        else:
                            top_idx = np.arange(len(sub_i))
                        for li in top_idx:
                            score = float(col[li])
                            if score >= min_cosine:
                                key = (sub_i[int(li)], j)
                                vec_hits[key] = max(vec_hits.get(key, -1.0), score)

            # Lexical / OpenCC / Acronym / Bilingual channel (symmetric top-K, cosine tie-break)
            lex_left_scores: dict[int, list[tuple[float, float, int]]] = defaultdict(list)
            lex_right_scores: dict[int, list[tuple[float, float, int]]] = defaultdict(list)
            feat_cache: dict[tuple[str, str], tuple[str, str, set[str], set[str], set[str]]] = {}

            def get_feat(name: str, model: str):
                fk = (name, model)
                val = feat_cache.get(fk)
                if val is None:
                    val = _lexical_features(strip_model_prefix(name, model))
                    feat_cache[fk] = val
                return val

            for (i, j), shared_model in pair_models.items():
                f_l = get_feat(left_reps[i][0].name, shared_model)
                f_r = get_feat(right_reps[j][0].name, shared_model)
                sc = _lexical_score(f_l, f_r)
                if sc > 0:
                    cos = pair_cos.get((i, j), 0.0)
                    if vectors and sc < 0.85 and cos < DEFAULT_LEXICAL_MIN_COSINE:
                        continue
                    lex_left_scores[i].append((sc, cos, j))
                    lex_right_scores[j].append((sc, cos, i))

            lex_hits: set[tuple[int, int]] = set()
            for i, scored in lex_left_scores.items():
                scored.sort(key=lambda x: (-x[0], -x[1], x[2]))
                for _, _, j in scored[:lexical_top_k]:
                    lex_hits.add((i, j))
            for j, scored in lex_right_scores.items():
                scored.sort(key=lambda x: (-x[0], -x[1], x[2]))
                for _, _, i in scored[:lexical_top_k]:
                    lex_hits.add((i, j))

            # Emit one deterministic representative pair per unique canonical pair (left_id, right_id).
            all_rep_hits = sorted(set(vec_hits) | lex_hits)
            for i, j in all_rep_hits:
                shared_model = pair_models[(i, j)]
                cos = pair_cos.get((i, j)) if vectors else vec_hits.get((i, j))
                chans: set[str] = set()
                if (i, j) in vec_hits:
                    chans.add("vector")
                if (i, j) in lex_hits:
                    chans.add("lexical")
                ln, _ = left_reps[i]
                rn, _ = right_reps[j]
                if ln.canonical_id == rn.canonical_id:
                    continue
                cpair = (ln.canonical_id, rn.canonical_id)
                if "vector" in chans:
                    vector_canonical_pairs.add(cpair)
                if "lexical" in chans:
                    lexical_canonical_pairs.add(cpair)
                prev = pair_info.get(cpair)
                if prev is None:
                    pair_info[cpair] = (shared_model, cos, set(chans), ln, rn)
                else:
                    prev_model, prev_cos, prev_chans, prev_ln, prev_rn = prev
                    use_new = (cos is not None and (prev_cos is None or cos > prev_cos)) or (
                        cos == prev_cos and (ln.ref, rn.ref) < (prev_ln.ref, prev_rn.ref)
                    )
                    best_cos = (
                        cos
                        if prev_cos is None
                        else (prev_cos if cos is None else max(prev_cos, cos))
                    )
                    pair_info[cpair] = (
                        shared_model if (use_new and shared_model) else (prev_model or shared_model),
                        best_cos,
                        prev_chans | chans,
                        ln if use_new else prev_ln,
                        rn if use_new else prev_rn,
                    )

    # Sort deterministically: highest cosine first, then refs.
    generated = [
        GeneratedCandidate(
            left_ref=ln.ref,
            right_ref=rn.ref,
            left_id=ln.canonical_id,
            right_id=rn.canonical_id,
            model=shared_model,
            cosine=round(cos, 4) if cos is not None else None,
            channels=tuple(sorted(chans)),
        )
        for (_, _), (shared_model, cos, chans, ln, rn) in sorted(
            pair_info.items(),
            key=lambda kv: (-(kv[1][1] if kv[1][1] is not None else -1.0), kv[1][3].ref, kv[1][4].ref),
        )
    ]

    cartesian_pairs = len(cartesian_canonical_pairs)
    blocked_pairs = len(blocked_canonical_pairs)
    total_cands = len(generated)
    reduction = 1.0 - (total_cands / cartesian_pairs) if cartesian_pairs else 0.0
    stats = CandidateGenerationStats(
        total_entities=len(nodes),
        unique_nodes=len(unique_buckets),
        cartesian_pairs=cartesian_pairs,
        blocked_pairs=blocked_pairs,
        vector_pairs=len(vector_canonical_pairs),
        lexical_pairs=len(lexical_canonical_pairs),
        total_candidates=total_cands,
        reduction_ratio=reduction,
        embed_unique_texts=len(embed_text_set),
        embed_cache_hits=embedder.cache_hits if embedder is not None else 0,
        embed_api_calls=embedder.api_calls if embedder is not None else 0,
    )
    return generated, stats
