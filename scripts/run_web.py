"""Start the web screens on http://127.0.0.1:8000."""

import sys
from pathlib import Path

import uvicorn

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from replenishment.config.settings import load_settings
from replenishment.container import Container
from replenishment.web.app import create_app

if __name__ == "__main__":
    uvicorn.run(create_app(Container(load_settings())), host="127.0.0.1", port=8000)
