"""V1: conservative, offline identity mapping over reviewed publications."""

import re
from collections import defaultdict
from dataclasses import dataclass

from .schema import Publication, normalized


@dataclass(frozen=True)
class Alignment:
    target_id: str
    model: str
    rule: str


def _single_model(video, models):
    # Require a standalone model segment, not a substring such as Mini 3 in Mini 3 Pro.
    title = normalized(video.title)
    primary = re.split(r"\s*\|\s*|\s+-\s+", title)[0]
    if primary not in models:
        return None
    products = {
        normalized(e.name)
        for e in video.entities
        if e.entity_type == "product" and e.scope == "v2:global"
    }
    if primary not in products:
        return None
    # Competing numbered products or model names in the rest of a title
    # make whole-video inheritance unsafe, even for a model without a manual.
    variants = {primary + suffix for suffix in (" fly more combo", " combo", " 畅飞套装")}
    if any(re.search(r"\d", name) and name != primary for name in products - variants):
        return None
    rest = title[len(primary) :]
    if re.search(r"\d|\bvs\b|对比", rest) or any(m in rest for m in models):
        return None
    return primary


def align_v1(publications: list[Publication]) -> dict[str, Alignment]:
    """Return changed IDs only. Targets are existing global or product-scoped entities.

    Matching uses complete names (including owner, side and markings). No
    translation, fuzzy matching, or changes to source facts or review receipts.
    """
    models = defaultdict(set)
    parts = defaultdict(set)
    for p in publications:
        if p.source_type != "document" or not p.metadata.get("model"):
            continue
        model = normalized(p.metadata["model"])
        for e in p.entities:
            name = normalized(e.name)
            if e.scope == "v2:global" and e.entity_type == "product" and name == model:
                models[model].add(e.id)
            elif normalized(e.scope) == "v2:product:" + model:
                parts[model, e.entity_type, name.removeprefix(model + " ")].add(e.id)

    changes = {}
    for p in publications:
        if p.source_type != "video":
            continue
        model = _single_model(p, models)
        if not model or len(models[model]) != 1:
            continue
        target = next(iter(models[model]))
        if not any(
            e.id == target
            and e.scope == "v2:global"
            and e.entity_type == "product"
            and normalized(e.name) == model
            for e in p.entities
        ):
            continue
        local = [e for e in p.entities if e.scope == "v2:video:" + p.external_id]
        named = [e for e in local if e.entity_type == "product" and normalized(e.name) == model]
        surfaces = {normalized(m.quote) for e in named for m in e.mentions}
        owners = {
            f.subject
            for f in p.facts
            if f.predicate == "contains" and f.assertion == "asserted" and f.object
        }
        for e in local:
            name = normalized(e.name)
            if e in named:
                changes[e.id] = Alignment(target, model, "exact_model")
            elif (
                e.entity_type == "product"
                and name in {"aircraft", "drone", "飞行器", "无人机"}
                and name in surfaces
                and e.id in owners
                and e.mentions
                and all(normalized(m.quote) == name for m in e.mentions)
            ):
                changes[e.id] = Alignment(target, model, "shared_surface_and_parts")
            elif name.startswith(model + " "):
                ids = parts[model, e.entity_type, name[len(model) + 1 :]]
                if len(ids) == 1:
                    changes[e.id] = Alignment(next(iter(ids)), model, "exact_product_part")
    return changes
