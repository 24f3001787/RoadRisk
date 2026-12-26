"""RoadRisk: rural-highway risk screening and intervention prioritiser (Theme 1).

Run:  python app.py   ->  http://127.0.0.1:5000
"""
import json
import os

from flask import Flask, jsonify, render_template, request

from roadrisk import interventions as iv
from roadrisk import validate
from roadrisk.scoring import EVIDENCE, LABELS, OLD_WEIGHTS, VIEWS, WEIGHTS, RiskModel
from roadrisk.segments import build_segments, load_settings, set_projection

ROOT = os.path.dirname(os.path.abspath(__file__))
P = lambda *a: os.path.join(ROOT, *a)

app = Flask(__name__)
SET = load_settings(P("config", "settings.json"))
set_projection(SET["projection_lat"])
SEGS, META = build_segments(P(*SET["highway_file"].split("/")), P("data", "optional"),
                            P("data", "optional", "crashes.csv"), centres=SET["urban_centres"])
MODEL = RiskModel(SEGS, META, ROOT)
CTX = MODEL.ctx
COSTS, INR = iv.load_costs(ROOT)


def _view():
    v = request.args.get("view", "all")
    return v if v in VIEWS else "all"


def _rural():
    return request.args.get("rural", "1") != "0"


@app.get("/")
def index():
    return render_template("index.html")


@app.get("/validation")
def validation_page():
    return render_template("validation.html", evidence=EVIDENCE, weights=WEIGHTS, old_weights=OLD_WEIGHTS, labels=LABELS)


@app.get("/report")
def report_page():
    return render_template("report.html")


@app.get("/api/context")
def api_context():
    sc = MODEL.scores["all"]
    return jsonify(
        telangana=CTX.get("telangana_2025"), derived=CTX.get("derived"), source=CTX.get("source"),
        table_refs=CTX.get("table_refs"), series=CTX.get("telangana_series"),
        weights=WEIGHTS, labels=LABELS, bbox=[min(s["lat"] for s in SEGS), min(s["lon"] for s in SEGS),
                                              max(s["lat"] for s in SEGS), max(s["lon"] for s in SEGS)],
        data_status=dict(
            geometry=dict(loaded=True, n_segments=len(SEGS), n_rural=int(MODEL.rural.sum()),
                          km=round(sum(s["length_m"] for s in SEGS) / 1000)),
            junctions=dict(loaded=META["has_junctions"], n=META["n_junction_pts"]),
            pois=dict(loaded=META["has_pois"], n=META["n_poi_pts"]),
            crashes=dict(loaded=META["has_crashes"], n=META["n_crashes"])),
        inr_per_unit=INR, cost_units=COSTS)


@app.get("/api/segments")
def api_segments():
    v, rural = _view(), _rural()
    hi, mid = MODEL.bands(v)
    feats = []
    for s in SEGS:
        if rural and not s["rural"]:
            continue
        sc = float(MODEL.scores[v][s["id"]])
        feats.append(dict(type="Feature",
                          geometry=dict(type="LineString", coordinates=s["coords"]),
                          properties=dict(id=s["id"], score=round(sc, 1),
                                          band="red" if sc >= hi else "orange" if sc >= mid else "green",
                                          conf=round(float(MODEL.conf[v][s["id"]]), 2))))
    return jsonify(type="FeatureCollection", features=feats, thresholds=dict(red=hi, orange=mid))


@app.get("/api/ranked")
def api_ranked():
    v, n = _view(), min(int(request.args.get("n", 20)), 100)
    out = []
    for r, i in enumerate(MODEL.ranked(v, n, _rural()), 1):
        d = MODEL.detail(i, v)
        out.append(dict(rank=r, id=i, label=d["label"], score=d["score"], band=d["band"],
                        confidence=d["confidence"], lat=d["lat"], lon=d["lon"],
                        reasons=[x["label"] for x in d["reasons"]]))
    return jsonify(out)


@app.get("/api/segment/<int:i>")
def api_segment(i):
    if not 0 <= i < len(SEGS):
        return jsonify(error="no such segment"), 404
    v = _view()
    d = MODEL.detail(i, v)
    d["interventions"] = iv.recommend(MODEL, i, v, COSTS)
    return jsonify(d)


@app.get("/api/plan")
def api_plan():
    try:
        budget = float(request.args.get("budget", 60))
    except ValueError:
        return jsonify(error="budget must be a number"), 400
    return jsonify(iv.plan(MODEL, max(0.0, budget), _view(), _rural(), ROOT))


@app.get("/api/validation")
def api_validation():
    bs_path = P(*SET["black_spots_file"].split("/"))
    # Same test with the village/pedestrian AND junction factors switched off: black-spot coordinates
    # are taken from village positions (and village access roads form junctions), so those two
    # factors could otherwise make the test circular.
    W = MODEL.W.copy()
    W[MODEL.names.index("peds")] = 0.0
    W[MODEL.names.index("conflict")] = 0.0
    return jsonify(
        completeness=validate.completeness(MODEL),
        sensitivity=validate.sensitivity(MODEL, trials=200),
        blackspots=validate.black_spot_check(MODEL, bs_path),
        blackspots_no_peds=validate.black_spot_check(MODEL, bs_path, scores=MODEL.compute("all", W=W)),
        weights=WEIGHTS, labels=LABELS)


if __name__ == "__main__":
    app.run(debug=False, port=int(os.environ.get("PORT", 5000)))
