"""Serve the synthetic demo on Render's single HTTPS origin."""

from base64 import b64decode, urlsafe_b64encode
import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile

import uvicorn
from fastapi import Request
from starlette.exceptions import HTTPException
from starlette.responses import JSONResponse
from starlette.staticfiles import StaticFiles


class Frontend(StaticFiles):
    async def get_response(self, path, scope):
        try:
            return await super().get_response(path, scope)
        except HTTPException as error:
            if (error.status_code != 404 or scope["method"] not in ("GET", "HEAD")
                    or path.split("/", 1)[0] == "api" or Path(path).suffix):
                raise
            return await super().get_response("index.html", scope)


def run():
    with NamedTemporaryFile(mode="w") as accounts:
        signing_seed = b64decode(os.environ.pop("RENDER_SIGNING_SEED"), validate=True)
        export_seed = b64decode(os.environ.pop("RENDER_EXPORT_SEED"), validate=True)
        os.environ.update(
            APP_ENV="production",
            DEMO_MODE="false",
            AI_MODE="cached",
            AUTH_USERS_FILE=accounts.name,
            FRONTEND_ORIGIN=os.environ["RENDER_EXTERNAL_URL"],
            REPORT_SIGNING_KEY=signing_seed.hex(),
            EXPORT_ENCRYPTION_KEY=urlsafe_b64encode(export_seed).decode(),
        )
        from app.auth import encode_password
        from app.main import app

        json.dump([{
            "user_id": "render-demo-controller",
            "username": "demo-controller",
            "display_name": "Demo Controller",
            "role": "controller",
            "password_hash": encode_password(os.environ.pop("RENDER_DEMO_PASSWORD")),
        }], accounts)
        accounts.flush()

        @app.middleware("http")
        async def synthetic_only(request: Request, call_next):
            if request.url.path == "/api/upload/files":
                return JSONResponse({"detail": "Use Load Synthetic Bundle on this hosted demo."}, 403)
            return await call_next(request)

        app.mount("/", Frontend(directory="web", html=True))
        uvicorn.run(app, host="0.0.0.0", port=int(os.environ.get("PORT", "10000")), workers=1)


if __name__ == "__main__":
    run()
