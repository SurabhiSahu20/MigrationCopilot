"""Bound request sizes before multipart parsing allocates staging memory."""

from fastapi import HTTPException
from starlette.responses import JSONResponse

MAX_FILE_BYTES = 32 * 1024 * 1024
MAX_UPLOAD_BYTES = 64 * 1024 * 1024
MAX_ROWS = 100_000
MAX_CELLS = 3_000_000
MAX_COLUMNS = 128
MAX_FILES = 7
MAX_CELL_CHARS = 32_768
MAX_XLSX_ENTRIES = 256
MAX_XLSX_UNCOMPRESSED_BYTES = 128 * 1024 * 1024
MAX_XLSX_ENTRY_BYTES = 32 * 1024 * 1024
MAX_XLSX_COMPRESSION_RATIO = 100.0


class RequestLimits:
    def __init__(self, app):
        self.app = app
        self.active_uploads = 0

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope["method"] not in {"POST", "PATCH", "PUT"}:
            await self.app(scope, receive, send)
            return
        upload = scope["path"] == "/api/upload/files"
        limit = MAX_UPLOAD_BYTES if upload else 64 * 1024
        headers = dict(scope["headers"])
        try:
            length = int(headers.get(b"content-length", b"0"))
        except ValueError:
            length = limit + 1
        if length > limit:
            await JSONResponse({"detail": "Request body exceeds the allowed size."}, 413)(scope, receive, send)
            return
        if upload and self.active_uploads >= 2:
            await JSONResponse({"detail": "Upload capacity reached. Try again shortly."}, 429)(scope, receive, send)
            return
        received = 0

        async def bounded_receive():
            nonlocal received
            message = await receive()
            received += len(message.get("body", b""))
            if received > limit:
                raise HTTPException(413, "Request body exceeds the allowed size.")
            return message

        if upload:
            self.active_uploads += 1
        try:
            await self.app(scope, bounded_receive, send)
        finally:
            if upload:
                self.active_uploads -= 1
