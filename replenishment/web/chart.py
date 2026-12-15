"""Draws the demand chart of S04 as plain SVG, so no script or external library is needed."""

from collections.abc import Mapping, Sequence

from markupsafe import Markup

from replenishment.domain.models import HORIZON_MONTHS

WIDTH, HEIGHT, MONTHS_SHOWN = 640, 220, 24


def demand_chart(history: Sequence[float], forecast: Mapping | None) -> Markup:
    """Grey bars = recorded months, purple bar = monthly forecast with its 80% range.

    Without a forecast only the recorded months are drawn.
    """
    recent = list(history[-MONTHS_SHOWN:])
    shown = dict(forecast) if forecast else {}
    upper = (shown.get("upper_80") or 0) / HORIZON_MONTHS
    lower = (shown.get("lower_80") or 0) / HORIZON_MONTHS
    middle = (shown.get("quantity_forecast") or 0) / HORIZON_MONTHS
    top = max([*recent, upper, middle, 1.0])
    slots = len(recent) + (HORIZON_MONTHS if forecast else 0)
    step = WIDTH / slots

    def bar(index: int, low: float, high: float, colour: str) -> str:
        low, high = max(low, 0.0), max(high, 0.0)
        height = (high - low) / top * HEIGHT
        y = HEIGHT - high / top * HEIGHT
        return (
            f'<rect x="{index * step + 2:.1f}" y="{y:.1f}" width="{step - 4:.1f}" '
            f'height="{height:.1f}" fill="{colour}"/>'
        )

    parts = [bar(i, 0, value, "#c9ced6") for i, value in enumerate(recent)]
    for i in range(len(recent), slots):
        parts += [bar(i, 0, middle, "#6B3FC9"), bar(i, lower, upper, "#6B3FC955")]
    # Only numbers computed above go into the markup, never user text.
    return Markup(  # noqa: S704
        f'<svg viewBox="0 0 {WIDTH} {HEIGHT + 2}" role="img" '
        f'aria-label="Monthly demand and forecast">{"".join(parts)}'
        f'<line x1="0" y1="{HEIGHT}" x2="{WIDTH}" y2="{HEIGHT}" stroke="#3F4A57"/></svg>'
    )
