"""Nightly jobs: rebuild demand, test and activate the configured model, refresh forecasts."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from replenishment.ai.service_client import ForecastServiceError
from replenishment.config.settings import load_settings
from replenishment.container import Container
from replenishment.services.model_gate import GateNotPassedError


def main() -> int:
    container = Container(load_settings())
    container.demand.rebuild_details()
    wanted = container.settings.forecast_model
    exit_code = 0
    for location_id in (i for i in container.stock.locations() if i.startswith("depot")):
        active = container.forecasts.active_model()
        if active is None or active["name"] != wanted:
            try:
                score = container.gate.activate(wanted, location_id)
                print(
                    f"Gate passed: {wanted} WAPE {score.model_wape:.1%}, "
                    f"average {score.baseline_wape:.1%}, {score.items} tests"
                )
            except (GateNotPassedError, ForecastServiceError) as error:
                print(f"Gate not passed: {error}")
        summary = container.refresh_job.run(location_id)
        print(f"{location_id}: {summary}")
        exit_code |= summary.status == "FAILED"
    print(f"Purged {container.refresh_job.purge()} forecasts past the retention period")
    return exit_code


if __name__ == "__main__":
    sys.exit(main())
