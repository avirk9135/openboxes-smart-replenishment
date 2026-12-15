"""Start the Forecast Service on the local machine (key is read from the environment or .env)."""

import argparse
import sys
from pathlib import Path

import uvicorn

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from forecast_service.app import app_from_environment
from replenishment.config.settings import load_env_file

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8001)
    load_env_file(Path(".env"))
    uvicorn.run(app_from_environment(), host="127.0.0.1", port=parser.parse_args().port)
