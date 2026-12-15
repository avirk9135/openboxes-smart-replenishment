"""Web screens of the replenishment workflow. Routes stay thin: check, call a service, render."""

from pathlib import Path
from typing import Annotated

from fastapi import Depends, FastAPI, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from starlette.middleware.sessions import SessionMiddleware

from replenishment.ai.service_client import ForecastServiceError
from replenishment.container import Container
from replenishment.domain.models import ForecastStatus, Role, Source
from replenishment.rules.input_validation import REASON_CODES, InputError
from replenishment.services.model_gate import GateNotPassed
from replenishment.services.reorder_service import ReportFilter
from replenishment.services.review_service import AccessDenied, CurrentUser
from replenishment.web.chart import demand_chart

WEB = Path(__file__).parent
HIGH_CONFIDENCE = 0.75
REVIEW_LIMIT = 0.60
SEE_OTHER = 303


class NotSignedIn(Exception):
    """No valid session."""


def confidence_label(score: float | None) -> str:
    """Wording of the ConfidenceChip from Assignment 2."""
    if score is None:
        return "No forecast"
    if score >= HIGH_CONFIDENCE:
        return "High confidence"
    return "Medium confidence" if score >= REVIEW_LIMIT else "Low confidence - review"


def create_app(container: Container) -> FastAPI:
    app = FastAPI(title="OpenBoxes Smart Replenishment (simulation)", docs_url=None, redoc_url=None)
    app.add_middleware(
        SessionMiddleware, secret_key=container.settings.session_secret, same_site="strict"
    )
    app.mount("/static", StaticFiles(directory=WEB / "static"), name="static")
    templates = Jinja2Templates(directory=WEB / "templates")
    templates.env.filters["confidence"] = confidence_label
    templates.env.filters["number"] = lambda v: "-" if v is None else f"{v:,.0f}"
    templates.env.globals["Source"] = Source
    depot = next(i for i in container.stock.locations() if i.startswith("depot"))
    depot_name = container.stock.locations()[depot]

    def current_user(request: Request) -> CurrentUser:
        user_id = request.session.get("user_id")
        known = container.stock.users().get(user_id)
        if known is None:
            raise NotSignedIn
        return CurrentUser(user_id, *known)

    def manager(user: Annotated[CurrentUser, Depends(current_user)]) -> CurrentUser:
        user.require(Role.MANAGER)
        return user

    def admin(user: Annotated[CurrentUser, Depends(current_user)]) -> CurrentUser:
        user.require(Role.ADMIN)
        return user

    Manager = Annotated[CurrentUser, Depends(manager)]
    Admin = Annotated[CurrentUser, Depends(admin)]

    def render(request: Request, page: str, user: CurrentUser | None, **data) -> HTMLResponse:
        notice = request.session.pop("notice", None)
        shared = {"user": user, "notice": notice, "depot_name": depot_name}
        return templates.TemplateResponse(request, page, {**shared, **data})

    def back_to(request: Request, url: str, notice: str) -> RedirectResponse:
        request.session["notice"] = notice
        return RedirectResponse(url, SEE_OTHER)

    @app.exception_handler(NotSignedIn)
    def to_login(request: Request, error: NotSignedIn) -> Response:
        return RedirectResponse("/login", SEE_OTHER)

    @app.exception_handler(AccessDenied)
    def denied(request: Request, error: AccessDenied) -> Response:
        user = current_user(request)
        container.log.write("access_denied", user_id=user.user_id, path=request.url.path)
        page = render(request, "message.html", user, title="Access denied", text=str(error))
        page.status_code = 403
        return page

    @app.exception_handler(InputError)
    def refused(request: Request, error: InputError) -> Response:
        container.log.write("input_rejected", path=request.url.path, reason=str(error))
        page = render(request, "message.html", current_user(request),
                      title="Input not accepted", text=str(error))
        page.status_code = 400
        return page

    @app.get("/login")
    def login_page(request: Request) -> HTMLResponse:
        return render(request, "login.html", None, users=container.stock.users())

    @app.post("/login")
    def login(request: Request, user_id: Annotated[str, Form()]) -> Response:
        if user_id not in container.stock.users():
            return RedirectResponse("/login", SEE_OTHER)
        request.session.clear()
        request.session["user_id"] = user_id
        return RedirectResponse("/", SEE_OTHER)

    @app.post("/logout")
    def logout(request: Request) -> Response:
        request.session.clear()
        return RedirectResponse("/login", SEE_OTHER)

    @app.get("/")
    def dashboard(request: Request, user: Manager) -> HTMLResponse:
        """S01 Replenishment Dashboard, with S03 when the last run failed."""
        lines = container.reorder.reorder_report(depot)
        sources = [line.estimate.source for line in lines]
        runs = container.forecasts.runs(depot)
        last_good = next((r for r in runs if r["status"] in ("SUCCESS", "PARTIAL")), None)
        return render(
            request, "dashboard.html", user, lines=lines,
            ai_count=sum(line.estimate.is_model_based for line in lines),
            review_count=sources.count(Source.AWAITING_REVIEW),
            unavailable_count=sources.count(Source.AI_UNAVAILABLE),
            last_run=runs[0] if runs else None, last_good=last_good,
        )

    @app.post("/forecasts/refresh")
    def refresh(request: Request, user: Manager) -> Response:
        result = container.refresh_job.run(depot)
        text = f"Forecast run {result.status}: {result.processed} items processed"
        return back_to(request, "/", text + (f". {result.error}" if result.error else ""))

    @app.get("/reorder-report")
    def reorder_report(
        request: Request, user: Manager, category: str = "", source: str = "", below: str = ""
    ) -> HTMLResponse:
        """S07 Reorder Report."""
        chosen = ReportFilter(category, source, below == "1")
        every = container.stock.stock_rules(depot, container.clock().date())
        return render(
            request, "reorder.html", user, lines=container.reorder.reorder_report(depot, chosen),
            chosen=chosen, categories=sorted({r.category for r in every}), sources=list(Source),
        )

    @app.get("/forecasts/{forecast_id}")
    def review_page(request: Request, user: Manager, forecast_id: str) -> HTMLResponse:
        """S04 Forecast Review with the S05 edit form."""
        forecast = container.reviews.find(forecast_id)
        history = container.reviews.history(forecast)
        line = next(
            x for x in container.reorder.reorder_report(depot)
            if x.rule.product_id == forecast["product_id"]
        )
        return render(
            request, "review.html", user, forecast=forecast, line=line,
            chart=demand_chart(history, forecast), reasons=REASON_CODES,
            edit_limit=container.reviews.edit_limit(forecast),
            can_review=Role.REVIEWER in user.roles,
            blocked=forecast["status"] == ForecastStatus.REJECTED_BY_RULE,
        )

    @app.post("/forecasts/review")
    async def review(request: Request, user: Manager) -> Response:
        form = {key: str(value) for key, value in (await request.form()).items()}
        action = container.reviews.decide(form, user)
        target = "/" if action == "REGENERATE" else "/reorder-report"
        return back_to(request, target, f"Decision saved: {action}")

    @app.get("/products/{product_id}")
    def empty_state(request: Request, user: Manager, product_id: str) -> HTMLResponse:
        """S06 Forecast Detail for items without a model forecast."""
        history = container.demand.monthly_history(depot, container.clock().date())
        line = next(
            (x for x in container.reorder.reorder_report(depot)
             if x.rule.product_id == product_id), None,
        )
        if line is None:
            raise InputError("product_id does not exist")
        return render(request, "empty.html", user, line=line,
                      months=len(history.get(product_id, [])))

    @app.get("/monitor")
    def monitor(request: Request, user: Admin) -> HTMLResponse:
        """S10 Forecast Model Monitor."""
        return render(
            request, "monitor.html", user, models=container.forecasts.models(),
            runs=container.forecasts.runs(depot), reviews=container.forecasts.reviews(),
            events=container.log.tail(8),
        )

    @app.post("/monitor/activate")
    def activate(request: Request, user: Admin, model: Annotated[str, Form()]) -> Response:
        if model not in {m["name"] for m in container.forecasts.models()}:
            raise InputError("model is not registered")
        try:
            score = container.gate.activate(model, depot)
        except (GateNotPassed, ForecastServiceError) as error:
            return back_to(request, "/monitor", f"Not activated. {error}")
        text = f"{model} is active: WAPE {score.model_wape:.1%}, average {score.baseline_wape:.1%}"
        return back_to(request, "/monitor", text)

    return app
