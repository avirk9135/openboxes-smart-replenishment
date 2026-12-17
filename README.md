# OpenBoxes Smart Replenishment

CSE325 Assignment 3 prototype. It simulates the replenishment workflow of
[OpenBoxes](https://github.com/openboxes/openboxes) and adds the AI-assisted demand forecast
designed in Assignments 1 and 2. All demo data is synthetic.

## Run it (Windows PowerShell, Python 3.11)

```powershell
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements-dev.txt
copy .env.example .env        # then write two long random strings after the empty names
.venv\Scripts\python scripts\setup_demo.py
```

Create a random string with `python -c "import secrets; print(secrets.token_hex(24))"`.
On Linux or macOS use `.venv/bin/python` and `cp`.

Open two terminals:

```powershell
.venv\Scripts\python scripts\run_service.py   # 1: Forecast Service, port 8001
```
```powershell
.venv\Scripts\python scripts\nightly.py       # 2: model gate and first forecasts
.venv\Scripts\python scripts\run_web.py       #    screens on http://127.0.0.1:8000
```

Sign in as `demo.reviewer` (review), `demo.admin` (model monitor), `demo.manager` or
`demo.clerk`. To see the fallback, stop terminal 1 and press **Refresh forecasts**.

## Check it

```powershell
.venv\Scripts\python -m pytest --cov --cov-report=term
.venv\Scripts\ruff check .
.venv\Scripts\ruff format --check .
.venv\Scripts\python -m evaluation.evaluate   # downloads 2 public datasets, writes evaluation/results
.venv\Scripts\python -m evaluation.analyse    # error groups, review limits, charts
.venv\Scripts\python scripts\coupling.py      # fan-in, fan-out, layer order
.venv\Scripts\python scripts\capture_evidence.py   # replays the demo, needs Microsoft Edge
```

The full evaluation takes about 10 minutes on an 8-core laptop.

## Assignment 4: V0, V1 and V2 on the new test set

```powershell
.venv\Scripts\python -m evaluation.a4_testset   # rebuilds evaluation/a4/testset.csv (32 cases)
.venv\Scripts\python -m evaluation.a4_compare   # V0 once, V1 (tag a3-final) and V2 three times
```

The pass rule is in `evaluation/a4/PASS_RULE.md`, every result in `evaluation/a4/results.csv`,
the totals in `evaluation/a4/summary.json`. V1 is checked out from the tag `a3-final` into a
temporary git worktree, so the tag must exist locally (`git fetch --tags`).
Set `FLAGGED_FALLBACK=average` in `.env` to switch V2 back to the A3 behaviour.

## Layout

| Folder | Content |
|---|---|
| `forecast_service/` | **AI component**: classifier, models, JSON contract, HTTP entry point |
| `replenishment/ai/` | `DemandForecaster` interface, adapters, HTTP client |
| `replenishment/rules/` | **Business rules**: order formula, guardrail, input validation |
| `replenishment/data/` | **Data access**: schema, repositories, event log |
| `replenishment/config/` | **Configuration** from environment variables |
| `replenishment/services/` | Reorder report, nightly job, review, model gate |
| `replenishment/web/` | Screens |
| `evaluation/`, `tests/`, `scripts/` | Evaluation, tests, run scripts |
| `docs/` | AI coding log, test runs, screens and logs used as evidence |

## Change the model

Set `FORECAST_MODEL=theta-v1` in `.env` and run `nightly.py`, or use **Model Monitor** as
`demo.admin`. A new model is one class in `forecast_service/models.py`. It is only switched on
if it beats the 12-month average by at least 10% on held-out months.

## Screens

All ten screens of the design are built. Click a product name on the dashboard or the
Reorder Report to open S08 (stock card); its **Edit inventory level** button opens S09.

## Licences

OpenBoxes is EPL-1.0; the `quantity_demand` CASE in `schema.sql` is copied from it. The PBS
(tsibbledata) and carparts (expsmooth) datasets are downloaded, not stored here.
