"""Intervention catalogue, effect sizes and budget planner.

Effect sizes are crash-reduction ranges published by the US Federal Highway
Administration (Proven Safety Countermeasures booklet, FHWA-SA-21-071 and the
cited fact sheets). They come from US studies; transfer to Indian highways is
an assumption and is stated wherever they are shown.
"""
from __future__ import annotations

import json
import os

FHWA = "FHWA Proven Safety Countermeasures (FHWA-SA-21-071)"

# id -> definition. `low`/`high` = % reduction range for the crash type named in `crash`.
CATALOG = {
    "curve_signs": dict(
        name="Chevron signs + in-lane curve warning markings", targets=["curve"], low=16, high=38,
        crash="non-intersection fatal/injury crashes (chevrons 16%) up to all crashes (in-lane markings 35-38%)",
        src=f"{FHWA}, FHWA-SA-21-035"),
    "centerline_rumble": dict(
        name="Centre-line rumble strips", targets=["crosssec"], low=44, high=64,
        crash="head-on fatal/injury crashes on two-lane rural roads", src=f"{FHWA}, FHWA-SA-21-036"),
    "shoulder_rumble": dict(
        name="Shoulder rumble strips", targets=["curve"], low=13, high=51,
        crash="single-vehicle run-off-road fatal/injury crashes on rural roads", src=f"{FHWA}, FHWA-SA-21-036"),
    "lighting": dict(
        name="Street / junction lighting (solar where grid is far)", targets=["night"], low=28, high=38,
        crash="night-time injury crashes (28% highways, 33-38% at intersections)", src=f"{FHWA}, FHWA-SA-21-050"),
    "ped_crossing": dict(
        name="High-visibility crossing with advance warning (RRFB where feasible)", targets=["peds"],
        low=25, high=47, crash="pedestrian crashes (up to 25-47%)", src=f"{FHWA}, FHWA-SA-21-049, -053"),
    "roundabout": dict(
        name="Convert the junction to a roundabout", targets=["conflict"], low=78, high=82,
        crash="fatal/injury crashes at converted junctions", src=f"{FHWA}, FHWA-SA-21-042"),
    "speed_enforcement": dict(
        name="Point-to-point / fixed speed cameras", targets=["speed"], low=20, high=37,
        crash="fatal/injury crashes (mobile up to 20%, point-to-point up to 37%)", src=f"{FHWA}, FHWA-SA-21-034"),
}

# Actions with no quantified effect in the source: listed, never counted in the plan.
UNQUANTIFIED = {
    "surface": "Repair or resurface the pavement (maintenance; no crash-reduction factor claimed)",
    "transition": "Advance lane-drop / work-zone signs and a traffic-management audit (no factor claimed)",
}


def load_costs(root="."):
    p = os.path.join(root, "config", "costs.json")
    d = json.load(open(p, encoding="utf-8"))
    return d["units"], d.get("inr_per_unit")


def applicable(s, comps):
    """-> list of intervention ids whose trigger is met for this segment."""
    h = lambda k: comps[k][0]
    out = []
    if h("curve") >= 0.45:
        out.append("curve_signs")
        if s["rural"] and s["oneway"]:
            out.append("shoulder_rumble")
    if not s["oneway"] and (s["lanes"] is None or s["lanes"] <= 2):
        out.append("centerline_rumble")
    if h("night") >= 0.6 and (h("conflict") >= 0.5 or h("peds") >= 0.5 or h("curve") >= 0.45):
        out.append("lighting")
    if h("peds") >= 0.5:
        out.append("ped_crossing")
    if h("conflict") >= 0.8 and s["rural"]:
        out.append("roundabout")
    if h("speed") >= 0.5 and s["rural"] and not s["is_link"] and not s["roundabout"]:
        out.append("speed_enforcement")
    return out


def recommend(model, i, view, costs):
    s = model.segs[i]
    pts = dict(zip(model.names, model.points(view)[i]))
    recs = []
    for iid in applicable(s, s["comps"]):
        d = CATALOG[iid]
        mid = (d["low"] + d["high"]) / 2
        benefit = sum(pts[t] for t in d["targets"]) * mid / 100 * s["length_m"] / 500
        recs.append(dict(id=iid, name=d["name"], effect=f"{d['low']}-{d['high']}%", crash=d["crash"],
                         source=d["src"], cost_units=costs[iid], benefit=round(benefit, 2),
                         targets=d["targets"], quantified=True))
    for k, txt in UNQUANTIFIED.items():
        if s["comps"][k][0] >= 0.6:
            recs.append(dict(id=k, name=txt, effect="not quantified", crash="", source="",
                             cost_units=None, benefit=0, targets=[k], quantified=False))
    recs.sort(key=lambda r: -(r["benefit"] / r["cost_units"]) if r["cost_units"] else 1)
    return recs


def plan(model, budget_units, view="all", rural_only=True, root="."):
    """Greedy benefit-per-cost selection. Costs are counted per carriageway segment
    (conservative: one lighting unit that serves both directions is charged twice)."""
    costs, inr = load_costs(root)
    cands = []
    for i, s in enumerate(model.segs):
        if rural_only and not s["rural"]:
            continue
        for r in recommend(model, i, view, costs):
            if r["quantified"] and r["benefit"] > 0:
                cands.append((r["benefit"] / r["cost_units"], i, r))
    cands.sort(key=lambda t: -t[0])
    spent, items, covered = 0.0, [], set()
    for ratio, i, r in cands:
        if spent + r["cost_units"] > budget_units:
            continue
        if any((i, t) in covered for t in r["targets"]):
            continue
        spent += r["cost_units"]
        covered.update((i, t) for t in r["targets"])
        items.append(dict(segment=i, label=model.label(model.segs[i]), lat=model.segs[i]["lat"],
                          lon=model.segs[i]["lon"], intervention=r["name"], id=r["id"],
                          effect=r["effect"], cost_units=r["cost_units"], benefit=r["benefit"],
                          source=r["source"]))
    pool = [i for i, s in enumerate(model.segs) if (s["rural"] or not rural_only)]
    total_pts = float(sum(model.scores[view][i] * model.segs[i]["length_m"] / 500 for i in pool)) or 1.0
    gain = float(sum(it["benefit"] for it in items))
    touched = {it["segment"] for it in items}
    touched_pts = float(sum(model.scores[view][i] * model.segs[i]["length_m"] / 500 for i in touched)) or 1.0
    for it in items:
        it["benefit"] = float(it["benefit"])
    return dict(budget_units=budget_units, spent_units=float(spent), n_items=len(items),
                n_segments=len(touched), benefit_points=round(gain, 1),
                pct_of_network_risk=round(100 * gain / total_pts, 2),
                pct_of_treated_risk=round(100 * gain / touched_pts, 1),
                inr=None if inr is None else round(spent * inr), items=items)
