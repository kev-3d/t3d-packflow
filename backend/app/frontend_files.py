"""Static serving for the built frontend, with cache headers suited to a hashed Vite build."""
from starlette.responses import Response
from starlette.staticfiles import StaticFiles
from starlette.types import Scope

# Vite names every built asset after its content (index-DW6rnk1g.js): a new build means new names.
ASSET_CACHE = "public, max-age=31536000, immutable"
# index.html (and the other top-level files) keep their names between builds, so the browser must
# check them on every load; otherwise, after a deploy, it keeps an old index.html pointing at the
# old bundle, and the app shows stale screens (e.g. "Unknown status" for new order statuses).
PAGE_CACHE = "no-cache"


class FrontendFiles(StaticFiles):
    async def get_response(self, path: str, scope: Scope) -> Response:
        response = await super().get_response(path, scope)
        if response.status_code in (200, 304):
            response.headers["Cache-Control"] = ASSET_CACHE if path.replace("\\", "/").startswith("assets/") else PAGE_CACHE
        return response
