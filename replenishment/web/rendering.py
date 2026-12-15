"""Turns data into pages. Jinja2 escapes every value by default."""

from pathlib import Path

from fastapi import Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates

from replenishment.domain.models import Source
from replenishment.rules.guardrail import GuardrailLimits
from replenishment.services.review_service import CurrentUser

WEB = Path(__file__).parent
SEE_OTHER = 303
HIGH_CONFIDENCE = 0.75
REVIEW_LIMIT = 1 - GuardrailLimits().max_relative_width


def confidence_label(score: float | None) -> str:
    """Wording of the ConfidenceChip from Assignment 2."""
    if score is None:
        return "No forecast"
    if score >= HIGH_CONFIDENCE:
        return "High confidence"
    return "Medium confidence" if score >= REVIEW_LIMIT else "Low confidence - review"


def _build_templates() -> Jinja2Templates:
    templates = Jinja2Templates(directory=WEB / "templates")
    templates.env.filters["confidence"] = confidence_label
    templates.env.filters["number"] = lambda v: "-" if v is None else f"{v:,.0f}"
    templates.env.globals["Source"] = Source
    return templates


_TEMPLATES = _build_templates()


def render(
    request: Request, page: str, user: CurrentUser | None, status: int = 200, **data: object
) -> HTMLResponse:
    shared = {
        "user": user,
        "notice": request.session.pop("notice", None),
        "depot_name": request.app.state.depot_name,
    }
    return _TEMPLATES.TemplateResponse(request, page, {**shared, **data}, status_code=status)


def back_to(request: Request, url: str, notice: str) -> RedirectResponse:
    """Redirect after a POST and show one message on the next page."""
    request.session["notice"] = notice
    return RedirectResponse(url, SEE_OTHER)
