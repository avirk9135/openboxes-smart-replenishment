"""The screens of Assignment 2. Routes stay thin: check, call a service, render."""

from typing import Annotated

from fastapi import APIRouter, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response

from replenishment.ai.service_client import ForecastServiceError
from replenishment.domain.models import ForecastStatus, ReorderLine, ReviewAction, Role, Source
from replenishment.rules.input_validation import REASON_CODES, InputError
from replenishment.services.model_gate import GateNotPassedError
from replenishment.services.reorder_service import ReportFilter
from replenishment.web.access import Admin, FormFields, Manager, Services
from replenishment.web.chart import demand_chart
from replenishment.web.rendering import SEE_OTHER, back_to, render

router = APIRouter()


def depot_of(request: Request) -> str:
    return request.app.state.depot


def line_for(request: Request, services: Services, product_id: str) -> ReorderLine:
    for line in services.reorder.reorder_report(depot_of(request)):
        if line.rule.product_id == product_id:
            return line
    raise InputError("product_id does not exist")


@router.get("/login")
def login_page(request: Request, services: Services) -> HTMLResponse:
    return render(request, "login.html", None, users=services.stock.users())


@router.post("/login")
def login(request: Request, services: Services, user_id: Annotated[str, Form()]) -> Response:
    if user_id not in services.stock.users():
        return RedirectResponse("/login", SEE_OTHER)
    request.session.clear()
    request.session["user_id"] = user_id
    return RedirectResponse("/", SEE_OTHER)


@router.post("/logout")
def logout(request: Request) -> Response:
    request.session.clear()
    return RedirectResponse("/login", SEE_OTHER)


@router.get("/")
def dashboard(request: Request, services: Services, user: Manager) -> HTMLResponse:
    """S01 Replenishment Dashboard, with S03 when the last run failed."""
    lines = services.reorder.reorder_report(depot_of(request))
    sources = [line.estimate.source for line in lines]
    runs = services.forecasts.runs(depot_of(request))
    return render(
        request,
        "dashboard.html",
        user,
        lines=lines,
        ai_count=sum(line.estimate.is_model_based for line in lines),
        review_count=sources.count(Source.AWAITING_REVIEW),
        unavailable_count=sources.count(Source.AI_UNAVAILABLE),
        last_run=runs[0] if runs else None,
        last_good=next((r for r in runs if r["status"] in ("SUCCESS", "PARTIAL")), None),
    )


@router.post("/forecasts/refresh")
def refresh(request: Request, services: Services, user: Manager) -> Response:
    result = services.refresh_job.run(depot_of(request))
    text = f"Forecast run {result.status}: {result.processed} items processed"
    return back_to(request, "/", text + (f". {result.error}" if result.error else ""))


@router.get("/reorder-report")
def reorder_report(request: Request, services: Services, user: Manager) -> HTMLResponse:
    """S07 Reorder Report."""
    query = request.query_params
    wanted = ReportFilter(
        query.get("category", ""), query.get("source", ""), query.get("below") == "1"
    )
    every = services.stock.stock_rules(depot_of(request), services.clock().date())
    return render(
        request,
        "reorder.html",
        user,
        lines=services.reorder.reorder_report(depot_of(request), wanted),
        chosen=wanted,
        categories=sorted({rule.category for rule in every}),
        sources=list(Source),
    )


@router.get("/forecasts/{forecast_id}")
def review_page(
    request: Request, services: Services, user: Manager, forecast_id: str
) -> HTMLResponse:
    """S04 Forecast Review with the S05 edit form."""
    forecast = services.reviews.find(forecast_id)
    return render(
        request,
        "review.html",
        user,
        forecast=forecast,
        line=line_for(request, services, forecast["product_id"]),
        chart=demand_chart(services.reviews.history(forecast), forecast),
        reasons=REASON_CODES,
        edit_limit=services.reviews.edit_limit(forecast),
        can_review=Role.REVIEWER in user.roles,
        blocked=forecast["status"] == ForecastStatus.REJECTED_BY_RULE,
    )


@router.post("/forecasts/review")
def review(
    request: Request,
    services: Services,
    user: Manager,
    form: FormFields,
) -> Response:
    action = services.reviews.decide(form, user)
    target = "/" if action is ReviewAction.REGENERATE else "/reorder-report"
    return back_to(request, target, f"Decision saved: {action}")


@router.get("/products/{product_id}")
def empty_state(
    request: Request, services: Services, user: Manager, product_id: str
) -> HTMLResponse:
    """S06 Forecast Detail for items without a model forecast."""
    line = line_for(request, services, product_id)
    history = services.demand.monthly_history(depot_of(request), services.clock().date())
    return render(request, "empty.html", user, line=line, months=len(history.get(product_id, [])))


@router.get("/monitor")
def monitor(request: Request, services: Services, user: Admin) -> HTMLResponse:
    """S10 Forecast Model Monitor."""
    return render(
        request,
        "monitor.html",
        user,
        models=services.forecasts.models(),
        runs=services.forecasts.runs(depot_of(request)),
        reviews=services.forecasts.reviews(),
        events=services.log.tail(8),
    )


@router.post("/monitor/activate")
def activate(
    request: Request, services: Services, user: Admin, model: Annotated[str, Form()]
) -> Response:
    if model not in {m["name"] for m in services.forecasts.models()}:
        raise InputError("model is not registered")
    try:
        score = services.gate.activate(model, depot_of(request))
    except (GateNotPassedError, ForecastServiceError) as error:
        return back_to(request, "/monitor", f"Not activated. {error}")
    text = f"{model} is active: WAPE {score.model_wape:.1%}, average {score.baseline_wape:.1%}"
    return back_to(request, "/monitor", text)
