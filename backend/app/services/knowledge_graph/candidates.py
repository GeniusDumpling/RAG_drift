"""Automatic cross-source candidate generation: Blocking + Chunked Vector + Inverted Lexical recall."""

from __future__ import annotations

import json
import math
import re
from collections import Counter, defaultdict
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

_VECTOR_CHUNK_L = 512
_VECTOR_CHUNK_R = 2048
_EMBED_FLUSH_BATCH_SIZE = 128
_MAX_BROAD_POSTING = 400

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
                    dict.fromkeys(
                        norm_simplified(a) for a in aliases if isinstance(a, str) and a.strip()
                    )
                )
                if len(cleaned) >= 2:
                    items.append((f"term:{idx}", cleaned))
        except (OSError, ValueError):
            pass
    return tuple(items)


ISOLATED_TYPES = frozenset(
    {"organization", "country", "location", "person", "region", "document", "event"}
)
HARDWARE_TYPES = frozenset({"product", "product_family", "component"})
NON_HARDWARE_TYPES = frozenset({"fault", "method", "protocol", "data"})
LOCAL_NOISE_TYPES = frozenset({"fault", "method"})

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
    """Disk-backed unit-normalized embedding cache with per-chunk flush for resumable full runs."""

    def __init__(
        self,
        service: BatchEmbedder | None,
        cache_dir: Path | None = None,
        *,
        model_name: str | None = None,
        cache_only: bool = False,
        batch_size: int = _EMBED_FLUSH_BATCH_SIZE,
    ) -> None:
        self._service = service
        self.model_name = model_name or (service.model_name if service is not None else "unknown")
        self._cache_only = cache_only
        self._batch_size = max(1, batch_size)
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
            for start in range(0, len(missing), self._batch_size):
                chunk = missing[start : start + self._batch_size]
                raw_vectors = self._service.embed_batch([t for t, _ in chunk])
                self.api_calls += 1
                self.embedded_texts += len(chunk)
                appended_lines: list[str] = []
                for (text, h), vec in zip(chunk, raw_vectors, strict=True):
                    unit = self._unit(vec)
                    self._vectors[h] = unit
                    result[text] = np.asarray(unit, dtype=np.float32)
                    appended_lines.append(
                        json.dumps({"h": h, "t": text, "v": unit}, ensure_ascii=False)
                    )
                if self._cache_path is not None and appended_lines:
                    with self._cache_path.open("a", encoding="utf-8") as fh:
                        fh.write("\n".join(appended_lines) + "\n")
                        fh.flush()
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
    skipped_local_noise_nodes: int = 0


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

    sorted_known_models = sorted(m for m in known_models if m)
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
        for km in sorted_known_models:
            if km in title_norm:
                pub_models.add(km)
        frozen_pub_models = frozenset(pub_models)
        doc_model = str(pub.metadata.get("model") or "")

        for idx, ent in enumerate(pub.entities):
            ref = f"{pub.source_id}/{pub.native_build_id}/entity/{idx}"
            canon = changes[ent.id].target_id if ent.id in changes else ent.id
            skind = scope_kind(ent.scope)
            ent_model = _extract_model_from_scope(ent.scope)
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


def _mentions_competing_model(
    entity_norm: str, target_model_norm: str, known_models: set[str]
) -> bool:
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
        if (len(n1.split()) >= 2) != (len(n2.split()) >= 2):
            return 0.90
    best = 0.0
    if g1 and g2:
        shared_c = g1 & g2
        if shared_c:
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


def _decompose_blocks(
    left_reps: list[EntityNode],
    right_reps: list[EntityNode],
    known_models: set[str],
) -> list[tuple[list[int], list[int], str]]:
    """Decompose cross-source pairs into disjoint (left_indices, right_indices, shared_model) blocks.

    Mathematically equivalent to _block_model() while avoiding O(L * R) Python loops on full-scale KGs.
    """
    blocks: list[tuple[list[int], list[int], str]] = []

    left_prod_by_model: dict[str, list[int]] = defaultdict(list)
    right_prod_by_model: dict[str, list[int]] = defaultdict(list)
    left_non_prod: list[int] = []
    right_non_prod: list[int] = []

    # Map normalized known model -> indices of nodes whose source/name mentions that model.
    left_mentions_model: dict[str, list[int]] = defaultdict(list)
    right_mentions_model: dict[str, list[int]] = defaultdict(list)

    for i, la in enumerate(left_reps):
        if la.scope_kind == "product" and la.model:
            left_prod_by_model[la.model].append(i)
        else:
            left_non_prod.append(i)
        for m in la.pub_models:
            if m in known_models:
                left_mentions_model[m].append(i)
        for km in known_models:
            if km and km not in la.pub_models and km in la.normalized_name:
                left_mentions_model[km].append(i)

    for j, rb in enumerate(right_reps):
        if rb.scope_kind == "product" and rb.model:
            right_prod_by_model[rb.model].append(j)
        else:
            right_non_prod.append(j)
        for m in rb.pub_models:
            if m in known_models:
                right_mentions_model[m].append(j)
        for km in known_models:
            if km and km not in rb.pub_models and km in rb.normalized_name:
                right_mentions_model[km].append(j)

    # 1. Right is product-scoped (model = M): pair with left nodes mentioning M (not competing).
    for model_str, r_idxs in right_prod_by_model.items():
        m_norm = norm_simplified(model_str)
        l_idxs = [
            i
            for i in left_mentions_model.get(m_norm, ())
            if not _mentions_competing_model(left_reps[i].normalized_name, m_norm, known_models)
            and not (
                left_reps[i].scope_kind == "product"
                and left_reps[i].model
                and norm_simplified(left_reps[i].model) != m_norm
            )
        ]
        if l_idxs:
            blocks.append((l_idxs, r_idxs, model_str))

    # 2. Left is product-scoped (model = M) and Right is non-product: pair with right nodes mentioning M.
    right_non_prod_set = set(right_non_prod)
    for model_str, l_idxs in left_prod_by_model.items():
        m_norm = norm_simplified(model_str)
        r_idxs = [
            j
            for j in right_mentions_model.get(m_norm, ())
            if j in right_non_prod_set
            and not _mentions_competing_model(right_reps[j].normalized_name, m_norm, known_models)
        ]
        if r_idxs:
            blocks.append((l_idxs, r_idxs, model_str))

    # 3. Both Left and Right are non-product: shared_model = rb.model or la.model.
    if left_non_prod and right_non_prod:
        r_by_model: dict[str, list[int]] = defaultdict(list)
        for j in right_non_prod:
            r_by_model[right_reps[j].model].append(j)
        l_by_model: dict[str, list[int]] = defaultdict(list)
        for i in left_non_prod:
            l_by_model[left_reps[i].model].append(i)

        def emit_type_split_blocks(l_all: list[int], r_all: list[int], model_str: str) -> None:
            l_iso: dict[str, list[int]] = defaultdict(list)
            r_iso: dict[str, list[int]] = defaultdict(list)
            l_gen: list[int] = []
            r_gen: list[int] = []
            for i in l_all:
                t = left_reps[i].entity_type
                if t in ISOLATED_TYPES:
                    l_iso[t].append(i)
                else:
                    l_gen.append(i)
            for j in r_all:
                t = right_reps[j].entity_type
                if t in ISOLATED_TYPES:
                    r_iso[t].append(j)
                else:
                    r_gen.append(j)
            for t, li in l_iso.items():
                rj = r_iso.get(t)
                if rj:
                    blocks.append((li, rj, model_str))
            if l_gen and r_gen:
                blocks.append((l_gen, r_gen, model_str))

        for rm, r_idxs in r_by_model.items():
            if rm:
                emit_type_split_blocks(left_non_prod, r_idxs, rm)
            else:
                for lm, l_idxs in l_by_model.items():
                    emit_type_split_blocks(l_idxs, r_idxs, lm)

    return blocks


def _estimate_block_valid_pairs(
    sub_i: list[int],
    sub_j: list[int],
    left_reps: list[EntityNode],
    right_reps: list[EntityNode],
) -> int:
    """Count unique canonical cross-source compatible pairs in O(|sub_i| + |sub_j|) time."""
    l_types: dict[str, set[str]] = defaultdict(set)
    r_types: dict[str, set[str]] = defaultdict(set)
    for i in sub_i:
        la = left_reps[i]
        l_types[la.entity_type].add(la.canonical_id)
    for j in sub_j:
        rb = right_reps[j]
        r_types[rb.entity_type].add(rb.canonical_id)
    total = 0
    for lt, lcids in l_types.items():
        for rt, rcids in r_types.items():
            if compatible_types(lt, rt):
                shared = len(lcids & rcids)
                total += len(lcids) * len(rcids) - shared
    return total


def _retrieve_vector_block(
    sub_i: list[int],
    sub_j: list[int],
    left_reps: list[EntityNode],
    right_reps: list[EntityNode],
    mat_l: np.ndarray,
    mat_r: np.ndarray,
    *,
    top_k: int,
    min_cosine: float,
) -> dict[tuple[int, int], float]:
    """Chunked BLAS Top-K retrieval with vectorized type-compat masking (bounded ~4 MB tile RAM)."""
    n_l, n_r = len(sub_i), len(sub_j)
    k_r = min(top_k, n_r)
    k_l = min(top_k, n_l)
    if k_r == 0 or k_l == 0:
        return {}

    # Build compact type compatibility table for vectorized tile masking.
    all_types = sorted(
        {left_reps[i].entity_type for i in sub_i} | {right_reps[j].entity_type for j in sub_j}
    )
    t_to_id = {t: idx for idx, t in enumerate(all_types)}
    n_t = len(all_types)
    type_compat = np.zeros((n_t, n_t), dtype=bool)
    for ti, ta in enumerate(all_types):
        for tj, tb in enumerate(all_types):
            type_compat[ti, tj] = compatible_types(ta, tb)

    lt_ids = np.array([t_to_id[left_reps[i].entity_type] for i in sub_i], dtype=np.int32)
    rt_ids = np.array([t_to_id[right_reps[j].entity_type] for j in sub_j], dtype=np.int32)

    # Track same-canonical_id collisions sparsely (only cids present on both sides).
    r_cid_pos: dict[str, list[int]] = defaultdict(list)
    for rj, j in enumerate(sub_j):
        r_cid_pos[right_reps[j].canonical_id].append(rj)
    same_cid_pairs_by_l: dict[int, list[int]] = {}
    for li, i in enumerate(sub_i):
        hits = r_cid_pos.get(left_reps[i].canonical_id)
        if hits:
            same_cid_pairs_by_l[li] = hits

    left_scores = np.full((n_l, k_r), -2.0, dtype=np.float32)
    left_indices = np.full((n_l, k_r), -1, dtype=np.int32)
    right_scores = np.full((n_r, k_l), -2.0, dtype=np.float32)
    right_indices = np.full((n_r, k_l), -1, dtype=np.int32)

    for l0 in range(0, n_l, _VECTOR_CHUNK_L):
        l1 = min(n_l, l0 + _VECTOR_CHUNK_L)
        ml_chunk = mat_l[l0:l1]
        lt_chunk = lt_ids[l0:l1]

        for r0 in range(0, n_r, _VECTOR_CHUNK_R):
            r1 = min(n_r, r0 + _VECTOR_CHUNK_R)
            tile = ml_chunk @ mat_r[r0:r1].T
            compat_tile = type_compat[lt_chunk[:, None], rt_ids[None, r0:r1]]
            tile = np.where(compat_tile, tile, -2.0)

            if same_cid_pairs_by_l:
                for li in range(l0, l1):
                    r_hits = same_cid_pairs_by_l.get(li)
                    if r_hits:
                        for rj in r_hits:
                            if r0 <= rj < r1:
                                tile[li - l0, rj - r0] = -2.0

            # Merge Left -> Right top k_r
            tile_w = r1 - r0
            take_r = min(k_r, tile_w)
            if take_r < tile_w:
                part_r = np.argpartition(tile, -take_r, axis=1)[:, -take_r:]
                cand_r_scores = np.take_along_axis(tile, part_r, axis=1)
                cand_r_idx = (part_r + r0).astype(np.int32)
            else:
                cand_r_scores = tile
                cand_r_idx = np.broadcast_to(
                    np.arange(r0, r1, dtype=np.int32)[None, :], (l1 - l0, tile_w)
                )
            comb_l_scores = np.concatenate([left_scores[l0:l1], cand_r_scores], axis=1)
            comb_l_idx = np.concatenate([left_indices[l0:l1], cand_r_idx], axis=1)
            keep_l = np.argpartition(comb_l_scores, -k_r, axis=1)[:, -k_r:]
            left_scores[l0:l1] = np.take_along_axis(comb_l_scores, keep_l, axis=1)
            left_indices[l0:l1] = np.take_along_axis(comb_l_idx, keep_l, axis=1)

            # Merge Right -> Left top k_l
            tile_h = l1 - l0
            take_l = min(k_l, tile_h)
            if take_l < tile_h:
                part_l = np.argpartition(tile, -take_l, axis=0)[-take_l:, :]
                cand_l_scores = np.take_along_axis(tile, part_l, axis=0).T
                cand_l_idx = (part_l + l0).T.astype(np.int32)
            else:
                cand_l_scores = tile.T
                cand_l_idx = np.broadcast_to(
                    np.arange(l0, l1, dtype=np.int32)[None, :], (r1 - r0, tile_h)
                )
            comb_r_scores = np.concatenate([right_scores[r0:r1], cand_l_scores], axis=1)
            comb_r_idx = np.concatenate([right_indices[r0:r1], cand_l_idx], axis=1)
            keep_r = np.argpartition(comb_r_scores, -k_l, axis=1)[:, -k_l:]
            right_scores[r0:r1] = np.take_along_axis(comb_r_scores, keep_r, axis=1)
            right_indices[r0:r1] = np.take_along_axis(comb_r_idx, keep_r, axis=1)

    vec_hits: dict[tuple[int, int], float] = {}
    l_rows, l_cols = np.where(left_scores >= min_cosine)
    for li, col in zip(l_rows.tolist(), l_cols.tolist(), strict=True):
        rj = int(left_indices[li, col])
        if rj >= 0:
            key = (sub_i[li], sub_j[rj])
            sc = float(left_scores[li, col])
            vec_hits[key] = max(vec_hits.get(key, -1.0), sc)

    r_rows, r_cols = np.where(right_scores >= min_cosine)
    for rj, col in zip(r_rows.tolist(), r_cols.tolist(), strict=True):
        li = int(right_indices[rj, col])
        if li >= 0:
            key = (sub_i[li], sub_j[rj])
            sc = float(right_scores[rj, col])
            vec_hits[key] = max(vec_hits.get(key, -1.0), sc)

    return vec_hits


def _retrieve_lexical_block(
    sub_i: list[int],
    sub_j: list[int],
    left_reps: list[EntityNode],
    right_reps: list[EntityNode],
    shared_model: str,
    mat_l: np.ndarray | None,
    mat_r: np.ndarray | None,
    *,
    lexical_top_k: int,
) -> tuple[set[tuple[int, int]], dict[tuple[int, int], float]]:
    """Inverted-index symmetric Top-K lexical retrieval with on-the-fly cosine tie-breaking."""
    if lexical_top_k <= 0 or not sub_i or not sub_j:
        return set(), {}

    has_vecs = mat_l is not None and mat_r is not None
    feat_l = [_lexical_features(strip_model_prefix(left_reps[i].name, shared_model)) for i in sub_i]
    feat_r = [_lexical_features(strip_model_prefix(right_reps[j].name, shared_model)) for j in sub_j]

    # Build right-side inverted indices.
    r_by_norm: dict[str, list[int]] = defaultdict(list)
    r_by_compact: dict[str, list[int]] = defaultdict(list)
    r_by_acronym: dict[str, list[int]] = defaultdict(list)
    r_by_token: dict[str, list[int]] = defaultdict(list)
    r_by_concept: dict[str, list[int]] = defaultdict(list)

    for rj, (n, c, toks, acros, concepts) in enumerate(feat_r):
        if n:
            r_by_norm[n].append(rj)
        if len(c) >= 2:
            r_by_compact[c].append(rj)
        for a in acros:
            r_by_acronym[a].append(rj)
        for t in toks:
            r_by_token[t].append(rj)
        for g in concepts:
            r_by_concept[g].append(rj)

    # Guard against ultra-broad postings only when both sides are huge (> _MAX_BROAD_POSTING).
    l_token_freq = Counter(t for _, _, toks, _, _ in feat_l for t in toks)
    l_concept_freq = Counter(g for _, _, _, _, concepts in feat_l for g in concepts)

    lex_left_scores: dict[int, list[tuple[float, float, int]]] = defaultdict(list)
    lex_right_scores: dict[int, list[tuple[float, float, int]]] = defaultdict(list)
    lex_cos: dict[tuple[int, int], float] = {}

    for li, f_l in enumerate(feat_l):
        n1, c1, t1, a1, g1 = f_l
        cand_rjs: set[int] = set()
        if n1 and n1 in r_by_norm:
            cand_rjs.update(r_by_norm[n1])
        if len(c1) >= 2 and c1 in r_by_compact:
            cand_rjs.update(r_by_compact[c1])
        for a in a1:
            if a in r_by_acronym:
                cand_rjs.update(r_by_acronym[a])
        for t in t1:
            post = r_by_token.get(t)
            if post and not (
                len(post) > _MAX_BROAD_POSTING and l_token_freq[t] > _MAX_BROAD_POSTING
            ):
                cand_rjs.update(post)
        for g in g1:
            post = r_by_concept.get(g)
            if post and not (
                len(post) > _MAX_BROAD_POSTING and l_concept_freq[g] > _MAX_BROAD_POSTING
            ):
                cand_rjs.update(post)

        if not cand_rjs:
            continue

        i = sub_i[li]
        la = left_reps[i]
        for rj in cand_rjs:
            j = sub_j[rj]
            rb = right_reps[j]
            if la.canonical_id == rb.canonical_id:
                continue
            if not compatible_types(la.entity_type, rb.entity_type):
                continue
            sc = _lexical_score(f_l, feat_r[rj])
            if sc <= 0:
                continue
            cos = float(np.dot(mat_l[li], mat_r[rj])) if has_vecs else 0.0
            if has_vecs and sc < 0.85 and cos < DEFAULT_LEXICAL_MIN_COSINE:
                continue
            lex_left_scores[i].append((sc, cos, j))
            lex_right_scores[j].append((sc, cos, i))
            if has_vecs:
                lex_cos[(i, j)] = cos

    lex_hits: set[tuple[int, int]] = set()
    for i, scored in lex_left_scores.items():
        scored.sort(key=lambda x: (-x[0], -x[1], x[2]))
        for _, _, j in scored[:lexical_top_k]:
            lex_hits.add((i, j))
    for j, scored in lex_right_scores.items():
        scored.sort(key=lambda x: (-x[0], -x[1], x[2]))
        for _, _, i in scored[:lexical_top_k]:
            lex_hits.add((i, j))
    return lex_hits, lex_cos


def generate_candidates(
    publications: list[Publication],
    *,
    v1_changes: dict[str, Alignment] | None = None,
    embedder: CachedEmbedder | None = None,
    top_k: int = DEFAULT_TOP_K,
    min_cosine: float = DEFAULT_MIN_COSINE,
    lexical_top_k: int = DEFAULT_LEXICAL_TOP_K,
    skip_local_fault_method: bool = True,
) -> tuple[list[GeneratedCandidate], CandidateGenerationStats]:
    """Generate cross-source candidate pairs via Block-Chunked Vector + Inverted Lexical recall."""
    nodes, known_models = _build_nodes(publications, v1_changes)

    # Collapse duplicate entity representations per (source_type, canonical_id, ...)
    # while merging pub_models across occurrences (local entities keep per-source canonical_id).
    unique_buckets: dict[
        tuple[str, str, str, str, str, str], list[EntityNode]
    ] = defaultdict(list)
    skipped_local_noise = 0
    for node in nodes:
        if (
            skip_local_fault_method
            and node.scope_kind == "local"
            and node.entity_type in LOCAL_NOISE_TYPES
        ):
            skipped_local_noise += 1
            continue
        key = (
            node.source_type,
            node.canonical_id,
            node.model,
            node.scope_kind,
            node.entity_type,
            node.normalized_name,
        )
        unique_buckets[key].append(node)

    rep_by_st: dict[str, list[EntityNode]] = defaultdict(list)
    for members in unique_buckets.values():
        first = members[0]
        if len(members) == 1:
            rep = first
        else:
            merged_models = frozenset().union(*(m.pub_models for m in members))
            rep = EntityNode(
                ref=first.ref,
                source_id=first.source_id,
                source_type=first.source_type,
                external_id=first.external_id,
                original_id=first.original_id,
                canonical_id=first.canonical_id,
                name=first.name,
                normalized_name=first.normalized_name,
                entity_type=first.entity_type,
                scope=first.scope,
                scope_kind=first.scope_kind,
                model=first.model,
                pub_models=merged_models,
                pub_title_norm=first.pub_title_norm,
            )
        rep_by_st[rep.source_type].append(rep)

    # Prepare embedding texts for all unique representations (raw simplified & model-stripped).
    embed_text_set: set[str] = set()
    sorted_known_models = sorted(m for m in known_models if m)
    for members in unique_buckets.values():
        rep = members[0]
        embed_text_set.add(simplify_chinese(rep.name))
        if rep.model:
            embed_text_set.add(simplify_chinese(strip_model_prefix(rep.name, rep.model)))
        for km in sorted_known_models:
            if rep.normalized_name.startswith(km + " "):
                embed_text_set.add(simplify_chinese(rep.name[len(km) + 1 :].strip()))

    vectors: dict[str, np.ndarray] = {}
    if embedder is not None and embed_text_set:
        vectors = embedder.embed_texts(sorted(embed_text_set))

    source_types = sorted(rep_by_st)
    cartesian_pairs = 0
    blocked_pairs = 0
    vector_canonical_pairs: set[tuple[str, str]] = set()
    lexical_canonical_pairs: set[tuple[str, str]] = set()
    pair_info: dict[tuple[str, str], tuple[str, float | None, set[str], EntityNode, EntityNode]] = {}

    def text_for(rep: EntityNode, model: str) -> str:
        return simplify_chinese(strip_model_prefix(rep.name, model))

    for i_st in range(len(source_types)):
        for j_st in range(i_st + 1, len(source_types)):
            st_left, st_right = _source_pair_order(source_types[i_st], source_types[j_st])
            left_reps = rep_by_st[st_left]
            right_reps = rep_by_st[st_right]
            if not left_reps or not right_reps:
                continue

            l_cids = {la.canonical_id for la in left_reps}
            r_cids = {rb.canonical_id for rb in right_reps}
            cartesian_pairs += len(l_cids) * len(r_cids) - len(l_cids & r_cids)

            blocks = _decompose_blocks(left_reps, right_reps, known_models)
            for sub_i, sub_j, shared_model in blocks:
                blocked_pairs += _estimate_block_valid_pairs(sub_i, sub_j, left_reps, right_reps)

                mat_l: np.ndarray | None = None
                mat_r: np.ndarray | None = None
                vec_hits: dict[tuple[int, int], float] = {}
                if vectors:
                    mat_l = np.stack([vectors[text_for(left_reps[i], shared_model)] for i in sub_i])
                    mat_r = np.stack([vectors[text_for(right_reps[j], shared_model)] for j in sub_j])
                    vec_hits = _retrieve_vector_block(
                        sub_i,
                        sub_j,
                        left_reps,
                        right_reps,
                        mat_l,
                        mat_r,
                        top_k=top_k,
                        min_cosine=min_cosine,
                    )

                lex_hits, lex_cos = _retrieve_lexical_block(
                    sub_i,
                    sub_j,
                    left_reps,
                    right_reps,
                    shared_model,
                    mat_l,
                    mat_r,
                    lexical_top_k=lexical_top_k,
                )

                for i, j in sorted(set(vec_hits) | lex_hits):
                    ln = left_reps[i]
                    rn = right_reps[j]
                    if ln.canonical_id == rn.canonical_id:
                        continue
                    cos = vec_hits.get((i, j))
                    if cos is None and (i, j) in lex_cos:
                        cos = lex_cos[(i, j)]
                    chans: set[str] = set()
                    if (i, j) in vec_hits:
                        chans.add("vector")
                    if (i, j) in lex_hits:
                        chans.add("lexical")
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
            key=lambda kv: (
                -(kv[1][1] if kv[1][1] is not None else -1.0),
                kv[1][3].ref,
                kv[1][4].ref,
            ),
        )
    ]

    total_cands = len(generated)
    reduction = 1.0 - (total_cands / cartesian_pairs) if cartesian_pairs else 0.0
    stats = CandidateGenerationStats(
        total_entities=len(nodes),
        unique_nodes=len(unique_buckets),
        cartesian_pairs=cartesian_pairs,
        blocked_pairs=min(blocked_pairs, cartesian_pairs),
        vector_pairs=len(vector_canonical_pairs),
        lexical_pairs=len(lexical_canonical_pairs),
        total_candidates=total_cands,
        reduction_ratio=reduction,
        embed_unique_texts=len(embed_text_set),
        embed_cache_hits=embedder.cache_hits if embedder is not None else 0,
        embed_api_calls=embedder.api_calls if embedder is not None else 0,
        skipped_local_noise_nodes=skipped_local_noise,
    )
    return generated, stats
