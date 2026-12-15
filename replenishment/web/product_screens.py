"""S08 Stock Card forecast tab and S09 Inventory Level form."""

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse, Response

from replenishment.domain.models import ForecastMode
from replenishment.web.access import FormFields, Manager, Services
from replenishment.web.chart import demand_chart
from replenishment.web.rendering import back_to, render
from replenishment.web.routes import depot_of, line_for

router = APIRouter()


@router.get("/products/{product_id}/stock-card")
def stock_card(
    request: Request, services: Services, user: Manager, product_id: str
) -> HTMLResponse:
    """S08: stock by lot, stock levels, and the demand figure the report uses."""
    depot = depot_of(request)
    line = line_for(request, services, product_id)
    today = services.clock().date()
    history = services.demand.monthly_history(depot, today).get(product_id, [])
    shown = services.forecasts.by_id(line.estimate.forecast_id or "")
    if not line.estimate.is_model_based:
        shown = None  # never draw an AI range next to a rule-based figure (D-04)
    return render(
        request,
        "stock_card.html",
        user,
        line=line,
        lots=services.stock.lots(depot, product_id),
        today=today.isoformat(),
        months=len(history),
        chart=demand_chart(history, shown) if history else None,
        forecasts=services.forecasts.for_product(depot, product_id),
    )


@router.get("/products/{product_id}/inventory-level")
def inventory_level_form(
    request: Request, services: Services, user: Manager, product_id: str
) -> HTMLResponse:
    """S09: form with the current values."""
    level = services.levels.find(depot_of(request), product_id)
    return render(request, "inventory_level.html", user, level=level, modes=list(ForecastMode))


@router.post("/products/{product_id}/inventory-level")
def save_inventory_level(
    request: Request, services: Services, user: Manager, product_id: str, form: FormFields
) -> Response:
    services.levels.save(depot_of(request), {**form, "product_id": product_id}, user)
    return back_to(request, f"/products/{product_id}/stock-card", "Inventory level saved")
