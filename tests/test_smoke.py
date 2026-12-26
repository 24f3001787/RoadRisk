"""Smoke tests. Synthetic layers are written to a temp dir ONLY to prove the
loaders work; they are never shipped and say nothing about real accuracy."""
import csv
import json
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

from roadrisk import interventions as iv, validate
from roadrisk.scoring import RiskModel
from roadrisk.segments import build_segments


def model(opt=None, crashes=None):
    segs, meta = build_segments(os.path.join(ROOT, "data/raw/nh65.geojson"), opt, crashes)
    return RiskModel(segs, meta, ROOT)


def test_base_pipeline():
    m = model()
    assert len(m.segs) > 1000
    for v in ("all", "day", "night"):
        assert 0 <= m.scores[v].min() and m.scores[v].max() <= 100
        assert (m.conf[v] > 0).all() and (m.conf[v] <= 1).all()
    assert abs(m.points("day").sum(axis=1) - m.scores["day"]).max() < 1e-9
    top = m.ranked("all", 20)
    assert len(top) == 20 and len(set(top)) == 20


def test_night_changes_unlit_more():
    m = model()
    unlit = [s["id"] for s in m.segs if s["lit"] == "no"]
    lit = [s["id"] for s in m.segs if s["lit"] == "yes"]
    d = lambda ids: sum(m.scores["night"][i] - m.scores["day"][i] for i in ids) / len(ids)
    assert d(unlit) > d(lit)


def test_plan_respects_budget_and_covers_once():
    m = model()
    for b in (0, 5, 60, 500):
        p = iv.plan(m, b, "all", True, ROOT)
        assert p["spent_units"] <= b + 1e-9
        seen = set()
        for it in p["items"]:
            for t in iv.CATALOG[it["id"]]["targets"]:
                assert (it["segment"], t) not in seen
                seen.add((it["segment"], t))
    assert iv.plan(m, 500, "all", True, ROOT)["benefit_points"] >= iv.plan(m, 60, "all", True, ROOT)["benefit_points"]


def test_optional_layers_and_validation_paths():
    base = model()
    with tempfile.TemporaryDirectory() as d:
        pick = base.ranked("all", 5)
        pts = [base.segs[i] for i in pick]
        fc = lambda feats: json.dump({"type": "FeatureCollection", "features": feats},
                                     open(os.path.join(d, feats[1]["_n"]), "w")) if False else None
        junc = {"type": "FeatureCollection", "features": [
            {"type": "Feature", "properties": {}, "geometry": {"type": "Point", "coordinates": [s["lon"], s["lat"]]}}
            for s in pts]}
        json.dump(junc, open(os.path.join(d, "junctions.geojson"), "w"))
        pois = {"type": "FeatureCollection", "features": [
            {"type": "Feature", "properties": {"place": "village"},
             "geometry": {"type": "Point", "coordinates": [pts[0]["lon"], pts[0]["lat"]]}}]}
        json.dump(pois, open(os.path.join(d, "pois.geojson"), "w"))
        cr = os.path.join(d, "crashes.csv")
        with open(cr, "w", newline="") as f:
            w = csv.writer(f); w.writerow(["lat", "lon", "killed", "injured"])
            w.writerow([pts[1]["lat"], pts[1]["lon"], 2, 1])
        m = model(d, cr)
        assert m.meta["has_junctions"] and m.meta["has_pois"] and m.meta["has_crashes"]
        assert m.segs[pts[1]["id"]]["killed"] == 2
        assert m.K[:, m.names.index("conflict")].all()          # now backed by data
        bs = os.path.join(d, "bs.csv")
        with open(bs, "w", newline="") as f:
            w = csv.writer(f); w.writerow(["name", "lat", "lon"])
            for i, s in enumerate(pts): w.writerow([f"t{i}", s["lat"], s["lon"]])
            w.writerow(["far", 10.0, 70.0])
        r = validate.black_spot_check(m, bs)
        assert r["status"] == "ok" and r["n_matched"] == 5 and "far" in r["unmatched"]
    assert validate.black_spot_check(base, os.path.join(ROOT, "data/validation/black_spots_nh65.csv"))["status"] in ("ok", "no_coordinates")


def test_sensitivity_and_completeness():
    m = model()
    s = validate.sensitivity(m, trials=30)
    assert -1 <= s["spearman_p5"] <= 1 and 0 <= s["top_overlap_p5"] <= 1
    c = validate.completeness(m)
    assert c["tag_coverage_pct"]["Lighting (lit)"] < 30        # honest: lighting is sparsely tagged


def test_api():
    import app as appmod
    c = appmod.app.test_client()
    for url in ("/", "/validation", "/report", "/api/context", "/api/segments?view=night", "/api/ranked?n=5",
                "/api/segment/10", "/api/plan?budget=30", "/api/validation"):
        r = c.get(url)
        assert r.status_code == 200, url
        if url.startswith("/api"):
            json.loads(r.data)
    assert c.get("/api/segment/999999").status_code == 404
    assert c.get("/api/plan?budget=abc").status_code == 400
    assert c.get("/api/segments?view=garbage").status_code == 200


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn(); print("ok  ", name)
