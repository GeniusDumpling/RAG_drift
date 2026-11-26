"""Topic-level bounded packing and deterministic pre-filtering."""

import re

from app.services.knowledge_graph.schema import digest

from .schema import TopicExtraction


def visible_posts(material):
    return [p for p in material.posts if p.available and p.post_type == 1 and p.text.strip()]


def topic_total_chars(material):
    return sum(len(p.text) for p in visible_posts(material))


def topic_payload(material):
    return dict(
        source=material.external_id,
        forum=material.forum,
        title=material.title,
        category_path=material.category_path,
        posts=[
            dict(
                post_number=p.number,
                author=p.author,
                reply_to=p.reply_to,
                accepted=p.accepted,
                text=p.text,
            )
            for p in visible_posts(material)
        ],
    )


def topic_fingerprint(material):
    return digest(topic_payload(material))


def prefilter_topic(material, *, max_topic_chars=12000):
    posts = visible_posts(material)
    if not posts:
        return TopicExtraction(
            uav_technical_related=False,
            has_graph_value=False,
            decision="skip",
            reason_code="no_usable_information",
            reason="主题无有效可见正文",
        )
    if topic_total_chars(material) > max_topic_chars:
        return TopicExtraction(
            uav_technical_related=True,
            has_graph_value=False,
            decision="defer",
            reason_code="topic_too_long",
            reason=f"主题总字符数超过单次上限 {max_topic_chars}",
        )
    if all(
        not re.sub(r"!\[[^]]*\]\([^)]*\)|https?://\S+", "", p.text).strip()
        or re.fullmatch(r"\[[^]]*\]\([^)]*\)", p.text.strip())
        for p in posts
    ):
        return TopicExtraction(
            uav_technical_related=False,
            has_graph_value=False,
            decision="defer",
            reason_code="unparsed_attachment",
            reason="主题仅包含尚未解析的附件或外部链接",
        )
    return None
