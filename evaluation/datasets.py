"""Loads the two public datasets of Assignment 1 and derives a depot-scale one from PBS."""

import hashlib
import urllib.request
import warnings
from pathlib import Path

import numpy as np
import pandas as pd
import rdata

FOLDER = Path(__file__).with_name("data")
SOURCES = {
    "PBS.rda": (
        "https://raw.githubusercontent.com/tidyverts/tsibbledata/master/data/PBS.rda",
        "aad7b30c05b724bb7d9df152605c116b9e1f167ae3a344d8950b8f6da43ffa3c",
    ),
    "carparts.rda": (
        "https://raw.githubusercontent.com/robjhyndman/expsmooth/master/data/carparts.rda",
        "81f1d1f1785278e376651ff447b6b0e0a2cf763373f01d61fe04fad0b7f20b0c",
    ),
}
MIN_NONZERO_MONTHS = 12
DEPOT_MONTHS = 60
DEPOT_LEVELS = (20.0, 2000.0)
DEPOT_DISPERSION = 20.0


def download() -> None:
    """Fetch the files once and refuse a copy whose checksum differs from ours."""
    FOLDER.mkdir(exist_ok=True)
    for name, (url, checksum) in SOURCES.items():
        path = FOLDER / name
        if not path.exists():
            urllib.request.urlretrieve(url, path)  # noqa: S310 - fixed https addresses above
        if hashlib.sha256(path.read_bytes()).hexdigest() != checksum:
            raise RuntimeError(f"{name} does not match the expected checksum")


def _read(name: str) -> object:
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        # carparts is a matrix of time series, which rdata's own "ts" reader cannot build.
        plain_matrix = {"ts": lambda data, _: data, "mts": lambda data, _: data}
        readers = {**rdata.conversion.DEFAULT_CLASS_MAP, **plain_matrix}
        return rdata.conversion.convert(rdata.parser.parse_file(FOLDER / name), readers)


def pbs() -> dict[str, np.ndarray]:
    """Monthly prescriptions per concession, type and ATC2 group; gap-free series only."""
    frame = pd.DataFrame(_read("PBS.rda")["PBS"])
    keys = ["Concession", "Type", "ATC2"]
    table = frame.groupby([*keys, "Month"], observed=True)["Scripts"].sum().unstack("Month")
    table = table.dropna()
    return {
        "|".join(map(str, key)): row.to_numpy(dtype=float)
        for key, row in table.iterrows()
        if (row > 0).sum() >= MIN_NONZERO_MONTHS
    }


def carparts() -> dict[str, np.ndarray]:
    """Monthly sales per car part; gap-free series with enough non-zero months."""
    values = np.asarray(_read("carparts.rda")["carparts"], dtype=float)
    return {
        f"part-{i}": column
        for i, column in enumerate(values.T)
        if not np.isnan(column).any() and (column > 0).sum() >= MIN_NONZERO_MONTHS
    }


def depot_scale(seed: int = 42) -> dict[str, np.ndarray]:
    """SEMI-SYNTHETIC: the PBS patterns shrunk to one depot, with count noise added.

    National totals are much smoother than one depot. Each series keeps its real trend and
    season, is scaled to a random monthly level between 20 and 2,000 units, cut to 5 years,
    and drawn from a negative binomial distribution around that level.
    """
    rng = np.random.default_rng(seed)
    result = {}
    for name, series in pbs().items():
        recent = series[-DEPOT_MONTHS:]
        level = np.exp(rng.uniform(*np.log(DEPOT_LEVELS)))
        if recent.mean() == 0:
            continue
        mean = recent / recent.mean() * level
        rate = rng.gamma(DEPOT_DISPERSION, np.maximum(mean, 1e-9) / DEPOT_DISPERSION)
        counts = rng.poisson(rate).astype(float)
        if (counts > 0).sum() >= MIN_NONZERO_MONTHS:
            result[name] = counts
    return result


LOADERS = {"pbs": pbs, "carparts": carparts, "depot": depot_scale}
