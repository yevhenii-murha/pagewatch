import hashlib
from functools import lru_cache
from pathlib import Path
from typing import Any

import jinja2
from fastapi import Request
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates

from app.core.i18n import DEFAULT_LANGUAGE, SUPPORTED_LANGUAGES, translate
from app.models.user import User
from app.web.csrf import ensure_csrf_cookie, get_csrf_token

TEMPLATES_DIR = Path(__file__).parent / "templates"
STATIC_DIR = Path(__file__).parent / "static"

# Our own environment, so that autoescaping is explicit rather than a default
templates = Jinja2Templates(
    env=jinja2.Environment(
        loader=jinja2.FileSystemLoader(TEMPLATES_DIR),
        autoescape=True,
        undefined=jinja2.StrictUndefined,
    )
)


@lru_cache(maxsize=32)
def _file_version(path: Path, mtime_ns: int, size: int) -> str:
    # mtime and size are only the cache key: an edited file is hashed again
    # without restarting the app
    return hashlib.sha256(path.read_bytes()).hexdigest()[:12]


def static_url(name: str) -> str:
    """The address of a file in static/, which changes together with its content.

    The browser then never uses an old copy from its cache.
    """
    path = STATIC_DIR / name
    stat = path.stat()
    return f"/static/{name}?v={_file_version(path, stat.st_mtime_ns, stat.st_size)}"


templates.env.globals["static_url"] = static_url


def page_language(request: Request, user: User | None) -> str:
    """The user's setting; for a visitor, the first Accept-Language tag."""
    if user is not None and user.language in SUPPORTED_LANGUAGES:
        return user.language
    header = request.headers.get("accept-language", "")
    first = header.split(",")[0].split(";")[0].strip().lower()
    return "uk" if first.split("-")[0] == "uk" else DEFAULT_LANGUAGE


def render(
    request: Request,
    template: str,
    context: dict[str, Any] | None = None,
    *,
    user: User | None = None,
    status_code: int = 200,
    headers: dict[str, str] | None = None,
) -> HTMLResponse:
    """Render a page with the shared context: t(), lang, user and csrf_token."""
    if user is None:
        user = getattr(request.state, "web_user", None)
    lang = page_language(request, user)

    def t(key: str, **params: object) -> str:
        return translate(key, lang, **params)

    response = templates.TemplateResponse(
        request,
        template,
        {
            "t": t,
            "lang": lang,
            "user": user,
            "csrf_token": get_csrf_token(request),
            **(context or {}),
        },
        status_code=status_code,
        headers=headers,
    )
    ensure_csrf_cookie(request, response)
    return response
