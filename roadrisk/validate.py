"""Honest validation. Three checks, each states what it can and cannot show.

1. Data completeness  - how much of the index rests on real tags vs assumptions.
2. Weight sensitivity - does the ranking survive reasonable changes to the priors?
3. Black-spot check   - do police/NHAI-identified black spots rank high? Runs only
                        when data/validation/black_spots_nh65.csv has coordinates.
"""
from __future__ import annotations

import csv
import math
import os

import numpy as np

from .scoring import LABELS, WEIGHTS
from .segments import Grid, xy


def completeness(model):
    n = len(model.segs)
    tags = {}
    for label, f in [("Lighting (lit)", lambda s: s["lit"] is not None),
                     ("Speed limit (maxspeed)", lambda s: s["maxspeed"] is not None),
                     ("Lane count (lanes)", lambda s: s["lanes"] is not None),
                     ("Surface", lambda s: s["surface"] is not None or s["smoothness"] is not None)]:
        tags[label] = round(100 * sum(f(s) for s in model.segs) / n, 1)
    comp = {LABELS[k]: round(100 * float(model.K[:, j].mean()), 1) for j, k in enumerate(model.names)}
    return dict(n_segments=n, n_rural=int(model.rural.sum()), tag_coverage_pct=tags,
                component_known_pct=comp,
                mean_confidence_pct=round(100 * float(model.conf["all"].mean()), 1),
                junction_data=model.meta["has_junctions"], poi_data=model.meta["has_pois"],
                crash_data=model.meta["has_crashes"])


def _rank(x):
    return np.argsort(np.argsort(x)).astype(float)


def sensitivity(model, trials=300, seed=7, view="all", top_frac=0.10):
    """Random weights (x0.6-1.4) and random shifts (+-0.25) to every *unknown* hazard value."""
    rng = np.random.default_rng(seed)
    base = model.scores[view]
    k = max(1, int(len(base) * top_frac))
    top0 = set(np.argsort(-base)[:k])
    rho, jac = [], []
    for _ in range(trials):
        W = model.W * rng.uniform(0.6, 1.4, size=model.W.shape)
        shift = rng.uniform(-0.25, 0.25, size=model.H.shape) * (~model.K)
        H = np.clip(model.H + shift, 0, 1)
        sc = model.compute(view, W, H)
        rho.append(float(np.corrcoef(_rank(base), _rank(sc))[0, 1]))
        top = set(np.argsort(-sc)[:k])
        jac.append(len(top0 & top) / len(top0 | top))
    return dict(trials=trials, view=view, top_pct=int(top_frac * 100),
                spearman_median=round(float(np.median(rho)), 3), spearman_p5=round(float(np.percentile(rho, 5)), 3),
                top_overlap_median=round(float(np.median(jac)), 3), top_overlap_p5=round(float(np.percentile(jac, 5)), 3))


def wilson(k, n, z=1.96):
    if n == 0:
        return (0.0, 0.0)
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return (max(0.0, c - h), min(1.0, c + h))


def binom_upper(k, n, p):
    return sum(math.comb(n, j) * p ** j * (1 - p) ** (n - j) for j in range(k, n + 1))


def black_spot_check(model, csv_path, view="all", match_m=200, scores=None):
    if not os.path.exists(csv_path):
        return dict(status="missing")
    rows = [r for r in csv.DictReader(open(csv_path, encoding="utf-8-sig"))]
    pts = []
    for r in rows:
        try:
            pts.append((r["name"], float(r["lat"]), float(r["lon"])))
        except (ValueError, KeyError, TypeError):
            pass
    if not pts:
        return dict(status="no_coordinates", n_listed=len(rows))
    samples = [(*xy(lon, lat), s["id"]) for s in model.segs for lon, lat in s["coords"]]
    grid = Grid(samples, 250.0)
    sc = model.scores[view] if scores is None else scores
    pct = _rank(sc) / (len(sc) - 1)          # 1.0 = highest score
    matched, unmatched = [], []
    for name, lat, lon in pts:
        x, y = xy(lon, lat)
        ids = {q[2] for q in grid.near(x, y, match_m)}
        if not ids:
            unmatched.append(name)
            continue
        best = max(ids, key=lambda i: sc[i])
        matched.append(dict(name=name, segment=int(best), score=round(float(sc[best]), 1),
                            percentile=round(100 * float(pct[best]), 1)))
    n = len(matched)
    out = dict(status="ok", n_listed=len(rows), n_with_coords=len(pts), n_matched=n,
               unmatched=unmatched, matched=sorted(matched, key=lambda m: -m["percentile"]), tops=[])
    for q in (0.10, 0.20, 0.30):
        k = sum(m["percentile"] >= 100 * (1 - q) for m in matched)
        lo, hi = wilson(k, n)
        out["tops"].append(dict(top_pct=int(q * 100), hits=k, of=n, rate=round(k / n, 3) if n else 0,
                                ci_low=round(lo, 3), ci_high=round(hi, 3),
                                chance=q, p_value=round(binom_upper(k, n, q), 4) if n else 1))
    out["median_percentile"] = round(float(np.median([m["percentile"] for m in matched])), 1) if n else None
    return out
