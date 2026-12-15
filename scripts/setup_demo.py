"""Create the demo depot. All products, requests and stock are synthetic (seed 42)."""

import argparse
import math
import sys
from datetime import date, timedelta
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from replenishment.config.settings import load_settings
from replenishment.container import Container
from replenishment.domain.models import Role

SEED = 42
DEPOT = "depot-central"
WARDS = ("ward-a", "ward-b", "clinic-north")
MONTHS = 48
MODELS = ("ets-v1", "theta-v1")

# name, category, level per month, growth per year, season strength, noise, share of months used
PRODUCTS = [
    ("Amoxicillin 500 mg caps", "Antibiotics", 600, 0.10, 0.25, 0.06, 1.0),
    ("Paracetamol 500 mg tabs", "Analgesics", 1400, 0.05, 0.10, 0.28, 1.0),
    ("ORS sachets", "Rehydration", 700, 0.15, 0.45, 0.07, 1.0),
    ("Surgical gloves, medium", "Consumables", 3000, 0.02, 0.0, 0.05, 1.0),
    ("Anti-venom vials", "Emergency", 12, 0.0, 0.0, 0.9, 0.3),
    ("Artemether-lumefantrine tabs", "Antimalarials", 900, 0.0, 0.60, 0.08, 1.0),
    ("Metformin 500 mg tabs", "Chronic care", 1100, 0.20, 0.0, 0.05, 1.0),
    ("Amlodipine 5 mg tabs", "Chronic care", 950, 0.22, 0.0, 0.05, 1.0),
    ("Salbutamol inhaler", "Respiratory", 160, 0.04, 0.40, 0.08, 1.0),
    ("Ceftriaxone 1 g vials", "Antibiotics", 420, 0.06, 0.15, 0.10, 1.0),
    ("IV cannula 20G", "Consumables", 1300, 0.03, 0.0, 0.06, 1.0),
    ("Syringe 5 ml", "Consumables", 4200, 0.04, 0.0, 0.05, 1.0),
    ("Ringer's lactate 1 L", "IV fluids", 520, 0.08, 0.30, 0.09, 1.0),
    ("Normal saline 1 L", "IV fluids", 800, 0.05, 0.10, 0.07, 1.0),
    ("Ibuprofen 400 mg tabs", "Analgesics", 780, -0.25, 0.0, 0.07, 1.0),
    ("Omeprazole 20 mg caps", "Chronic care", 640, 0.12, 0.0, 0.06, 1.0),
    ("Azithromycin 250 mg tabs", "Antibiotics", 380, 0.0, 0.35, 0.22, 1.0),
    ("Vitamin A capsules", "Nutrition", 300, 0.0, 0.0, 0.85, 1.0),
    ("Zinc sulphate 20 mg tabs", "Nutrition", 450, 0.10, 0.35, 0.12, 1.0),
    ("Snake-bite kit", "Emergency", 4, 0.0, 0.0, 0.3, 0.25),
    ("Chest drain set", "Surgical", 6, 0.0, 0.0, 0.3, 0.4),
    ("Dialysis catheter", "Surgical", 5, 0.0, 0.0, 1.0, 0.35),
    ("Oxytocin 10 IU ampoules", "Maternal health", 350, 0.06, 0.0, 0.08, 1.0),
    ("Insulin glargine pen (new)", "Chronic care", 60, 0.0, 0.0, 0.10, 1.0),
]
NEW_PRODUCT = "Insulin glargine pen (new)"
NEW_PRODUCT_MONTHS = 4
SHARE_PICKED_SHORT = 0.03  # the ward asked for more than the depot could pick
USERS = {
    "demo.clerk": (Role.ASSISTANT,),
    "demo.manager": (Role.MANAGER,),
    "demo.reviewer": (Role.MANAGER, Role.REVIEWER),
    "demo.admin": (Role.MANAGER, Role.ADMIN),
}


def month_starts(today: date, count: int) -> list[date]:
    """First day of the last `count` months, the current month included."""
    index = today.year * 12 + today.month - 1
    return [date(i // 12, i % 12 + 1, 1) for i in range(index - count + 1, index + 1)]


def demand_for(rng: np.random.Generator, spec: tuple, age: int, month: date) -> int:
    """Synthetic demand of one product in one month."""
    _, _, level, growth, season, noise, share = spec
    if rng.random() > share:
        return 0
    trend = (1 + growth) ** (age / 12)
    wave = 1 + season * math.cos(2 * math.pi * (month.month - 1) / 12)
    return max(round(level * trend * wave * rng.lognormal(0, noise)), 1)


def build(container: Container, today: date) -> None:
    """Fill an empty database, then run the (unchanged) nightly demand job."""
    rng = np.random.default_rng(SEED)
    container.database.create_schema()
    places = [
        (DEPOT, "Central Depot"),
        ("ward-a", "Ward A"),
        ("ward-b", "Ward B"),
        ("clinic-north", "North Clinic"),
    ]
    months = month_starts(today, MONTHS + 1)
    with container.database.connect() as connection:
        connection.executemany("INSERT INTO location VALUES (?, ?)", places)
        for name, roles in USERS.items():
            user_id = name.replace(".", "-")
            connection.execute("INSERT INTO user VALUES (?, ?)", (user_id, name))
            connection.executemany(
                "INSERT INTO user_role VALUES (?, ?)", [(user_id, role) for role in roles]
            )
        for month in months:
            for ward in WARDS:
                for part, day in enumerate((5, 20)):
                    issued = month + timedelta(days=day - 1)
                    if issued <= today:
                        request = f"req-{month:%Y%m}-{ward}-{part}"
                        connection.execute(
                            "INSERT INTO requisition VALUES (?, ?, 'ISSUED', ?, ?, ?)",
                            (request, request.upper(), DEPOT, ward, issued.isoformat()),
                        )
        for number, spec in enumerate(PRODUCTS, start=1):
            _add_product(connection, rng, number, spec, months, today)
    container.demand.rebuild_details()
    for model in MODELS:
        container.forecasts.register_model(model)


def _add_product(connection, rng, number, spec, months, today) -> None:
    name, category, level = spec[:3]
    product_id = f"prod-{number:03d}"
    connection.execute(
        "INSERT INTO product VALUES (?, ?, ?, ?, 1)",
        (product_id, f"OB{number:04d}", name, category),
    )
    first = len(months) - 1 - NEW_PRODUCT_MONTHS if name == NEW_PRODUCT else 0
    for age, month in enumerate(months):
        if age < first:
            continue
        total = demand_for(rng, spec, age, month)
        slots = len(WARDS) * 2
        for slot, quantity in enumerate(rng.multinomial(total, [1 / slots] * slots)):
            ward, part = WARDS[slot // 2], slot % 2
            issued = month + timedelta(days=(5, 20)[part] - 1)
            if quantity == 0 or issued > today:
                continue
            short = rng.random() < SHARE_PICKED_SHORT
            connection.execute(
                "INSERT INTO requisition_item VALUES (?, ?, ?, ?, ?, 'ORIGINAL', ?)",
                (
                    f"{product_id}-{month:%Y%m}-{slot}",
                    f"req-{month:%Y%m}-{ward}-{part}",
                    product_id,
                    int(quantity),
                    int(quantity * 0.7) if short else int(quantity),
                    "STOCKOUT" if short else None,
                ),
            )
    monthly = level * spec[6]
    levels = [math.ceil(monthly * factor) for factor in (1, 2, 3.5)]
    if name == NEW_PRODUCT:
        levels = [None, None, None]
    connection.execute(
        """INSERT INTO inventory_level (id, location_id, product_id, min_quantity,
               reorder_quantity, max_quantity, forecast_mode)
           VALUES (?, ?, ?, ?, ?, ?, 'AI_ASSISTED')""",
        (f"level-{number:03d}", DEPOT, product_id, *levels),
    )
    good = int(monthly * rng.uniform(0.5, 2.5))
    lots = [
        ("good", good, today + timedelta(days=400)),
        ("expired", int(monthly * 0.1), today - timedelta(days=10)),
    ]
    connection.executemany(
        "INSERT INTO product_availability VALUES (?, ?, ?, ?, ?, ?)",
        [
            (f"{product_id}-{lot}", product_id, DEPOT, lot, expiry.isoformat(), quantity)
            for lot, quantity, expiry in lots
        ],
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fresh", action="store_true", help="delete the old demo database first")
    arguments = parser.parse_args()
    container = Container(load_settings())
    path = Path(container.settings.database_path)
    if path.exists():
        if not arguments.fresh:
            sys.exit(f"{path} already exists. Use --fresh to rebuild it.")
        path.unlink()
    build(container, date.today())
    print(f"Created {path} with {len(PRODUCTS)} synthetic products.")


if __name__ == "__main__":
    main()
