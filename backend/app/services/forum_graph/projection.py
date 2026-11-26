"""Compile reviewed forum v2 topic extractions into the shared KG contract."""

from app.services.knowledge_graph.schema import Entity, Evidence, Fact, Publication

from .extraction import validate_topic_result
from .windows import topic_total_chars


def compile_output(material, output, policy, build_id, *, max_topic_chars=12000):
    validated = validate_topic_result(
        material, policy, output["extraction"], max_topic_chars=max_topic_chars
    )
    if validated["decision"] != "extract":
        raise ValueError("未经前置判断通过，禁止编译图谱发布")
    root = next(p for p in material.posts if p.number == 1)
    receipt = validated["receipt"]
    entities = [
        Entity(
            id=e["id"],
            name=e["name"],
            entity_type=e["entity_type"],
            scope=e["scope"],
            mentions=[],
        )
        for e in sorted(validated["entities"], key=lambda item: item["id"])
    ]
    accepted_answer = any(p.accepted for p in material.posts)
    facts = [
        Fact(
            subject=rel["subject_id"],
            predicate=rel["predicate"],
            object=rel["object_id"],
            value=None,
            attribute=None,
            kind="relation",
            assertion="asserted",
            qualifiers=rel["qualifiers"],
            details={"summary": rel["summary"]},
            evidence=[
                Evidence(
                    quote=rel["summary"],
                    review_id=receipt,
                    locator=dict(
                        type="forum",
                        schema="forum-v2",
                        source_fingerprint=material.fingerprint,
                        build_id=build_id,
                        review_version=policy,
                        source_id=material.source_id,
                        content_item_id=material.content_item_id,
                        source_site_id=material.source_site_id,
                        forum=material.forum,
                        topic_id=material.topic_id,
                        url=material.url,
                        post_id=root.id,
                        post_number=1,
                        author=root.author,
                        author_id=root.author_id,
                        source_role="claim",
                        act="topic_summary",
                        evaluations=[],
                        accepted_answer=accepted_answer,
                    ),
                )
            ],
        )
        for rel in validated["relations"]
    ]
    return Publication(
        adapter_version="forum-v2",
        source_type="forum",
        external_id=material.external_id,
        native_build_id=build_id,
        source_fingerprint=material.fingerprint,
        extractor_version=policy,
        title=material.title,
        url=material.url,
        metadata=dict(
            content_item_id=material.content_item_id,
            forum=material.forum,
            topic_id=material.topic_id,
            post_count=len(material.posts),
            total_chars=topic_total_chars(material),
        ),
        entities=entities,
        facts=facts,
    )
