"""Transparent engineering-risk index (NOT a crash predictor).

No stretch-level crash outcomes were available, so the index is not fitted to
crashes. Each component is a 0-1 hazard derived from measured road features;
weights are derived from published risk ratios (see EVIDENCE) and stress-tested on the validation page. Components
whose inputs are missing are flagged `known=False` and lower the confidence.
"""
from __future__ import annotations

import json
import os

import numpy as np

# Weights come from published evidence, not opinion.  Rule: weight is proportional
# to ln(RR), where RR = how many times riskier the worst state of that factor is
# than the best state.  (Crash-risk factors combine multiplicatively, as in the
# AASHTO Highway Safety Manual, so log-risks add.)  Each RR and its source is below.
# "basis" = published number; "judgment" = no usable published number, set to a
# modest 1.3 and flagged on the Validation page.
EVIDENCE = dict(
    curve=dict(rr=2.05, basis="published",
               src="AASHTO HSM horizontal-curve CMF (via FHWA): R=150 m, 0.1 mile curve gives 2.05 vs tangent"),
    night=dict(rr=3.0, basis="published",
               src="NHTSA DOT HS 810 948: fatality rate per mile about 3x higher at night than by day"),
    speed=dict(rr=round((80 / 60) ** 4.1, 2), basis="published",
               src="Elvik (2009) power model, rural fatal crashes exponent 4.1; 80 vs 60 km/h"),
    crosssec=dict(rr=round(1 / (1 - 0.189 * 0.96), 2), basis="published",
                  src="MoRTH 2025 Table 1.5: head-on = 18.9% of deaths; FHWA-SA-21-025: median barrier cuts cross-median fatal/injury crashes up to 96%"),
    conflict=dict(rr=round(1 / (1 - 0.78), 2), basis="published",
                  src="FHWA Proven Safety Countermeasures: roundabout cuts fatal+injury crashes 78-82% vs stop control (low end used)"),
    peds=dict(rr=round(1 / (1 - 0.36), 2), basis="published",
              src="FHWA: marked/enhanced crossings cut pedestrian crashes 25-47% (midpoint 36%)"),
    surface=dict(rr=1.3, basis="judgment", src="No usable published RR for Indian highways; set low on purpose"),
    transition=dict(rr=1.3, basis="judgment", src="No usable published RR; set low on purpose"),
)
_raw = {k: float(np.log(v["rr"])) for k, v in EVIDENCE.items()}
WEIGHTS = {k: round(v / sum(_raw.values()), 3) for k, v in _raw.items()}
OLD_WEIGHTS = dict(curve=0.22, crosssec=0.18, night=0.18, speed=0.12,
                   conflict=0.18, peds=0.12, surface=0.08, transition=0.07)  # first expert guess, kept for comparison

LABELS = dict(
    curve="Curve sharpness", crosssec="Head-on / run-off exposure", night="Night visibility",
    speed="Speed environment", conflict="Junctions & merge points",
    peds="Pedestrian & settlement exposure", surface="Pavement condition",
    transition="Road works, lane drops & structures")

# View multipliers: darkness raises the weight of visibility, curves and pedestrians.
VIEW_MULT = dict(
    day=dict(night=0.3),
    night=dict(night=2.0, curve=1.3, peds=1.2))
VIEWS = ("all", "day", "night")

DEFAULT_NIGHT_SHARE = 0.416     # overwritten from MoRTH 2025 Annexure 42 (see context json)


def _ctx(root):
    p = os.path.join(root, "data", "context", "telangana_2025.json")
    return json.load(open(p, encoding="utf-8")) if os.path.exists(p) else {}


# ------------------------------------------------------------------ hazards
def hazards(s, meta):
    """-> {component: (hazard 0-1, known?, plain-language text)}"""
    c = {}
    rural = s["rural"]

    # 1. curve sharpness (measured from geometry)
    r = s["min_radius_m"]
    if s["is_link"] or s["roundabout"] or r is None:
        c["curve"] = (0.0, True, "Ramp, roundabout or very short piece: curve scored under junctions")
    else:
        h = 1.0 if r < 150 else 0.8 if r < 300 else 0.45 if r < 600 else 0.15 if r < 1000 else 0.0
        c["curve"] = (h, True, f"Curve with minimum radius about {r} m (measured from OpenStreetMap geometry)"
                      if r < 1000 else "Mostly straight alignment")

    # 2. cross-section / head-on exposure
    lanes = s["lanes"]
    if not s["oneway"]:
        c["crosssec"] = (1.0 if (lanes is None or lanes <= 2) else 0.8, True,
                         "Undivided two-way carriageway: head-on and overtaking crashes possible")
    elif lanes is None:
        c["crosssec"] = (0.4, False, "Divided carriageway, lane count not recorded")
    elif lanes == 1:
        c["crosssec"] = (0.5, True, "Single-lane carriageway: no room to avoid a stopped vehicle")
    else:
        c["crosssec"] = (0.2 if lanes == 2 else 0.15, True,
                         f"Divided highway with {lanes} lanes per direction (low head-on risk)")

    # 3. night visibility
    lit = s["lit"]
    if lit == "yes":
        c["night"] = (0.0, True, "Street lighting is recorded as present")
    elif lit == "no":
        c["night"] = (1.0, True, "Recorded as unlit in OpenStreetMap")
    else:
        c["night"] = ((0.7, False, "Lighting not recorded; assumed unlit on rural highway (verify on site)")
                      if rural else (0.3, False, "Lighting not recorded; urban section, probably lit (verify)"))

    # 4. speed environment
    v = s["maxspeed"]
    if v is None:
        c["speed"] = ((0.6, False, "Speed limit not recorded; rural highways are typically driven fast")
                      if rural else (0.4, False, "Speed limit not recorded"))
    else:
        h = 0.85 if v >= 80 else 0.55 if v >= 60 else 0.3 if v >= 40 else 0.1
        c["speed"] = (h, True, f"Posted limit {v} km/h")

    # 5. junctions & merge points
    ev = s["n_evidence"] + (s["n_junction"] or 0)
    known = s["n_junction"] is not None
    if ev == 0:
        c["conflict"] = ((0.05, True, "No junction found within range") if known
                         else (0.3 if rural else 0.2, False,
                               "Side-road junctions not loaded; only ramps and roundabouts are visible"))
    else:
        h = 0.55 if ev == 1 else 0.8 if ev == 2 else 1.0
        c["conflict"] = (h, known, f"{ev} junction/merge point(s) within the stretch"
                         + ("" if known else " (ramps/roundabouts only; side roads not loaded)"))

    # 6. pedestrians & settlements
    if s["n_ped_poi"] is not None:
        k = s["n_ped_poi"] + 2 * (s["n_settle"] or 0)
        h = min(1.0, 0.2 * k)
        c["peds"] = (h, True, f"{s['n_ped_poi']} crossings/bus stops/schools nearby, "
                     f"{s['n_settle']} settlement(s) within 500 m" if k else "No settlement or crossing point nearby")
    else:
        c["peds"] = ((0.5, False, "Footpath/sidewalk tagged (pedestrians present); crossings not loaded")
                     if s["foot"] else
                     ((0.3, False, "Settlements and crossings not loaded") if rural
                      else (0.4, False, "Settlements and crossings not loaded")))

    # 7. pavement
    sm, sf = s["smoothness"], s["surface"]
    if sm in ("bad", "very_bad", "horrible", "very_horrible", "impassable"):
        c["surface"] = (1.0, True, f"Pavement recorded as {sm.replace('_', ' ')}")
    elif sm == "intermediate":
        c["surface"] = (0.6, True, "Pavement recorded as intermediate quality")
    elif sm in ("good", "excellent"):
        c["surface"] = (0.1, True, f"Pavement recorded as {sm}")
    elif sf in ("unpaved", "gravel", "dirt", "ground", "compacted"):
        c["surface"] = (0.9, True, f"Unpaved surface ({sf})")
    elif sf in ("asphalt", "concrete", "paved", "paving_stones"):
        c["surface"] = (0.2, True, f"Paved ({sf}); condition not recorded")
    else:
        c["surface"] = (0.3, False, "Surface and condition not recorded")

    # 8. works, lane drops, structures
    if s["construction"]:
        c["transition"] = (1.0, True, "Road under construction: work-zone hazard")
    elif s["lane_drop"]:
        c["transition"] = (0.85, True, "Lane count drops just ahead: merge/bottleneck")
    elif s["bridge"] or s["tunnel"]:
        c["transition"] = (0.45, True, "Bridge or tunnel section")
    else:
        c["transition"] = (0.0, True, "")
    return c


# ------------------------------------------------------------------ model
class RiskModel:
    def __init__(self, segs, meta, root="."):
        self.segs, self.meta, self.root = segs, meta, root
        self.ctx = _ctx(root)
        self.night_share = self.ctx.get("derived", {}).get("night_share", DEFAULT_NIGHT_SHARE)
        self.names = list(WEIGHTS)
        comps = [hazards(s, meta) for s in segs]
        for s, c in zip(segs, comps):
            s["comps"] = c
        self.H = np.array([[c[n][0] for n in self.names] for c in comps])
        self.K = np.array([[c[n][1] for n in self.names] for c in comps], dtype=bool)
        self.W = np.array([WEIGHTS[n] for n in self.names])
        self.rural = np.array([s["rural"] for s in segs])
        self.scores = {v: self.compute(v) for v in VIEWS}
        self.conf = {v: self.confidence(v) for v in VIEWS}

    # ---- numerics
    def mult(self, view):
        return np.array([VIEW_MULT.get(view, {}).get(n, 1.0) for n in self.names])

    def points(self, view, W=None, H=None):
        """per-segment, per-component score points (sum over components = score)."""
        W = self.W if W is None else W
        H = self.H if H is None else H
        if view == "all":
            n = self.night_share
            return n * self.points("night", W, H) + (1 - n) * self.points("day", W, H)
        w = W * self.mult(view)
        return 100.0 * H * w / w.sum()

    def compute(self, view, W=None, H=None):
        return self.points(view, W, H).sum(axis=1)

    def confidence(self, view):
        if view == "all":
            return self.night_share * self.confidence("night") + (1 - self.night_share) * self.confidence("day")
        w = self.W * self.mult(view)
        return (self.K * w).sum(axis=1) / w.sum()

    # ---- presentation helpers
    def bands(self, view):
        sc = self.scores[view]
        return float(np.quantile(sc, 0.90)), float(np.quantile(sc, 0.65))

    def band_of(self, view, score):
        hi, mid = self.bands(view)
        return "red" if score >= hi else "orange" if score >= mid else "green"

    def label(self, s):
        ref = s["ref"].split(";")[0] or "NH"
        ref = "service road" if ref.startswith("SR") else ref
        where = (f"{s['dist_centre_km']:.0f} km {s['from_centre']} of {s['centre']}" if s["centre"]
                 else f"{s['lat']:.3f}, {s['lon']:.3f}")
        return (f"{ref} · {where}"
                + (f" · heading {s['heading']}" if s["oneway"] else " · two-way"))

    def ranked(self, view="all", n=20, rural_only=True, sep_m=700):
        import math
        from .segments import xy
        order = np.argsort(-self.scores[view])
        chosen, pts = [], []
        for i in order:
            s = self.segs[i]
            if rural_only and not s["rural"]:
                continue
            x, y = xy(s["lon"], s["lat"])
            if any((x - px) ** 2 + (y - py) ** 2 < sep_m ** 2 for px, py in pts):
                continue
            chosen.append(int(i))
            pts.append((x, y))
            if len(chosen) >= n:
                break
        return chosen

    def detail(self, i, view="all"):
        s = self.segs[i]
        pts = self.points(view)[i]
        total = float(pts.sum()) or 1.0
        comps = []
        for k, n in enumerate(self.names):
            h, known, text = s["comps"][n]
            comps.append(dict(key=n, label=LABELS[n], hazard=round(h, 2), known=bool(known),
                              points=round(float(pts[k]), 1), text=text))
        reasons = [c for c in sorted(comps, key=lambda c: -c["points"]) if c["points"] > 0.5][:3]
        return dict(id=i, label=self.label(s), name=s["name"], way=s["way"], lat=s["lat"], lon=s["lon"],
                    length_m=s["length_m"], rural=s["rural"], score=round(float(self.scores[view][i]), 1),
                    confidence=round(float(self.conf[view][i]), 2),
                    band=self.band_of(view, float(self.scores[view][i])),
                    comps=comps, reasons=reasons,
                    observed=dict(crashes=s["crashes"], killed=s["killed"], injured=s["injured"])
                    if self.meta["has_crashes"] else None,
                    tags=dict(lanes=s["lanes"], maxspeed=s["maxspeed"], lit=s["lit"], surface=s["surface"],
                              oneway=s["oneway"], min_radius_m=s["min_radius_m"]))
