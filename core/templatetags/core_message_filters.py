from django import template

register = template.Library()


@register.filter
def show_for_scope(tags: str, scope: str) -> bool:
    """
    Show message when:
    - it has no scope-* tag (legacy messages), OR
    - it has scope-<current_scope>.
    """
    tags = tags or ""
    scope = scope or "core"
    parts = set(tags.split())
    scoped = [p for p in parts if p.startswith("scope-")]
    if not scoped:
        return True
    return f"scope-{scope}" in parts


@register.filter
def strip_scope_tags(tags: str) -> str:
    """Remove internal scope-* tags so they don't affect Bootstrap alert class names."""
    tags = tags or ""
    clean = [p for p in tags.split() if not p.startswith("scope-")]
    return " ".join(clean).strip() or "info"

