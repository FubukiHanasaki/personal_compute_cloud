"""Bound JSON requests before parsing. Author: FubukiHanasaki."""

import uuid
from pcc_agent.video_contract import VIDEO_INPUT_BYTES
from starlette.responses import JSONResponse


class BodyLimitMiddleware:
    def __init__(self, app, max_bytes):
        self.app, self.max_bytes = app, max_bytes

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope["method"] not in {"POST", "PUT", "PATCH"}:
            return await self.app(scope, receive, send)
        # Video references are individually bounded at 2 MiB, up to the native
        # H3 nine-reference ceiling. Other endpoints retain their existing limit.
        max_bytes = self.max_bytes
        if scope.get("path") in {
            "/v1/videos/generations",
            "/api/v1/videos/generations",
        }:
            max_bytes = VIDEO_INPUT_BYTES
        elif scope.get("path") == "/api/v1/jobs":
            max_bytes = max(max_bytes, VIDEO_INPUT_BYTES)
        embedding = scope.get("path") == "/v1/embeddings"
        if embedding:
            max_bytes = 512 * 1024
        state = scope.setdefault("state", {})
        state["request_id"] = uuid.uuid4().hex
        headers = dict(scope["headers"])
        try:
            declared = int(headers.get(b"content-length", b"0"))
        except ValueError:
            declared = max_bytes + 1
        # A list of arbitrarily tiny chunks can exhaust memory long before the
        # byte limit. Keep buffering cost proportional to actual body bytes.
        body, size = bytearray(), 0
        while declared <= max_bytes:
            event = await receive()
            if event["type"] == "http.disconnect":
                return
            data = event.get("body", b"")
            size += len(data)
            if size > max_bytes:
                break
            body.extend(data)
            if not event.get("more_body"):
                sent = False

                async def replay():
                    nonlocal sent
                    if not sent:
                        sent = True
                        return {
                            "type": "http.request",
                            "body": bytes(body),
                            "more_body": False,
                        }
                    return await receive()

                return await self.app(scope, replay, send)
        response = JSONResponse(
            {
                "error": {
                    "code": "INPUT_TOO_LONG" if embedding else "request_too_large",
                    "message": "请求体超过上限",
                    "request_id": state["request_id"],
                }
            },
            status_code=413,
            headers={"X-Request-ID": state["request_id"]},
        )
        return await response(scope, receive, send)
