"""Stop other sites from embedding the pages that hold admin controls.

A page on another site could otherwise show the admin page inside its own frame and invite clicks. The admin
pages answer with ``X-Frame-Options: SAMEORIGIN`` and ``frame-ancestors 'self'`` so only Stagewatch's own pages
(the dashboard editor's preview) may frame them. Dashboards are not changed: they can still be shown in another
page. Pure ASGI middleware, so it adds nothing to a response that already sets these headers.
"""

from __future__ import annotations

PROTECTED = frozenset({"/admin", "/dashboard-editor"})
NOSNIFF = frozenset({"/addons/bundle.js", "/addons/bundle.css"})


class FramingMiddleware:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        path = scope.get("path", "") if scope["type"] == "http" else ""
        path = path.rstrip("/") or "/"
        if path not in PROTECTED and path not in NOSNIFF:
            await self.app(scope, receive, send)
            return

        async def wrapped(message):
            if message["type"] == "http.response.start":
                headers = list(message.get("headers", []))
                have = {k.lower() for k, _ in headers}
                extra = []
                if b"x-content-type-options" not in have:
                    extra.append((b"x-content-type-options", b"nosniff"))
                if path in PROTECTED:
                    if b"x-frame-options" not in have:
                        extra.append((b"x-frame-options", b"SAMEORIGIN"))
                    if b"content-security-policy" not in have:
                        extra.append((b"content-security-policy", b"frame-ancestors 'self'"))
                message = {**message, "headers": headers + extra}
            await send(message)

        await self.app(scope, receive, wrapped)
