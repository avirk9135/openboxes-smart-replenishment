"""Puts the web application together: session, static files, routes and error pages."""

from fastapi import FastAPI, Request
from fastapi.responses import RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from starlette.middleware.sessions import SessionMiddleware

from replenishment.container import Container
from replenishment.rules.input_validation import InputError
from replenishment.services.review_service import AccessDeniedError
from replenishment.web import product_screens
from replenishment.web.access import NotSignedInError, current_user, get_container
from replenishment.web.rendering import SEE_OTHER, WEB, render
from replenishment.web.routes import router


def _to_login(request: Request, error: Exception) -> Response:
    return RedirectResponse("/login", SEE_OTHER)


def _denied(request: Request, error: Exception) -> Response:
    user = current_user(request)
    get_container(request).log.write("access_denied", user_id=user.user_id, path=request.url.path)
    return render(request, "message.html", user, 403, title="Access denied", text=str(error))


def _refused(request: Request, error: Exception) -> Response:
    get_container(request).log.write("input_rejected", path=request.url.path, reason=str(error))
    return render(
        request,
        "message.html",
        current_user(request),
        400,
        title="Input not accepted",
        text=str(error),
    )


def create_app(container: Container) -> FastAPI:
    app = FastAPI(title="OpenBoxes Smart Replenishment (simulation)", docs_url=None, redoc_url=None)
    locations = container.stock.locations()
    app.state.container = container
    app.state.depot = next(i for i in locations if i.startswith("depot"))
    app.state.depot_name = locations[app.state.depot]
    app.add_middleware(
        SessionMiddleware, secret_key=container.settings.session_secret, same_site="strict"
    )
    app.mount("/static", StaticFiles(directory=WEB / "static"), name="static")
    app.include_router(router)
    app.include_router(product_screens.router)
    app.add_exception_handler(NotSignedInError, _to_login)
    app.add_exception_handler(AccessDeniedError, _denied)
    app.add_exception_handler(InputError, _refused)
    return app
