from django.contrib.messages import get_messages
from django.contrib.messages import api as messages_api


def _module_scope_from_path(path: str) -> str:
    if not path:
        return "core"
    p = path.strip("/").lower()
    if not p:
        return "core"
    first = p.split("/", 1)[0]
    if first in {"inventory", "sales", "accounting", "reports", "payroll"}:
        return first
    return "core"


class ModuleScopedMessagesMiddleware:
    """
    Prevent flash-message bleed when users jump between modules.
    Also exposes request.module_scope for template/UI scoping.
    """

    SESSION_KEY = "_last_module_scope"
    _patched = False

    def __init__(self, get_response):
        self.get_response = get_response
        self._patch_messages_api()

    @classmethod
    def _patch_messages_api(cls):
        if cls._patched:
            return
        original_add_message = messages_api.add_message

        def scoped_add_message(request, level, message, extra_tags="", fail_silently=False):
            scope = getattr(request, "module_scope", None) or _module_scope_from_path(getattr(request, "path", ""))
            tag = f"scope-{scope}"
            tags = (extra_tags or "").strip()
            if "scope-" not in tags:
                tags = f"{tags} {tag}".strip()
            return original_add_message(request, level, message, extra_tags=tags, fail_silently=fail_silently)

        messages_api.add_message = scoped_add_message
        cls._patched = True

    def __call__(self, request):
        current_scope = _module_scope_from_path(getattr(request, "path", ""))
        request.module_scope = current_scope

        previous_scope = request.session.get(self.SESSION_KEY)
        if previous_scope and previous_scope != current_scope:
            # Consume and discard stale messages from previous module.
            list(get_messages(request))

        request.session[self.SESSION_KEY] = current_scope
        return self.get_response(request)

