from starlette.exceptions import HTTPException
from starlette.responses import JSONResponse

from app.storage import MAX_DOCUMENT_BYTES


class DocumentBodyLimit:
    """Count streamed body bytes as well as checking a declared content length."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if (
            scope["type"] != "http"
            or scope.get("method") != "POST"
            or (
                scope.get("path") not in {"/api/reimbursements", "/api/signature-requests"}
                and not (
                    scope.get("path", "").startswith("/api/accountant/requests/")
                    and scope.get("path", "").endswith("/evidence")
                )
            )
        ):
            return await self.app(scope, receive, send)
        limit = MAX_DOCUMENT_BYTES + 128 * 1024
        headers = dict(scope.get("headers", []))
        if (
            headers.get(b"content-length", b"").isdigit()
            and int(headers[b"content-length"]) > limit
        ):
            return await JSONResponse({"detail": "document_too_large"}, status_code=413)(
                scope, receive, send
            )
        total = 0

        async def limited_receive():
            nonlocal total
            message = await receive()
            if message["type"] == "http.request":
                total += len(message.get("body", b""))
                if total > limit:
                    raise HTTPException(413, "document_too_large")
            return message

        await self.app(scope, limited_receive, send)
