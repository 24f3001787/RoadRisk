"""Raw OSM highway ways -> ~500 m analysis segments with *measured* features.

Everything here is derived from files the user supplies. Nothing is invented:
a tag that is missing in OpenStreetMap stays None and is flagged "unknown"
downstream instead of being silently treated as good or bad.
"""
from __future__ import annotations

import csv
import json
import math
import os
import re
from collections import defaultdict

R_EARTH = 6371008.8
LAT0 = 17.3                      # projection origin latitude (study area is 16.95-17.70 N)
DEFAULT_CENTRES = [dict(name="Hyderabad", lat=17.3850, lon=78.4867, radius_km=25.0)]
# "Rural" = farther than radius_km from the nearest urban centre (config/settings.json); no centres = all rural.
CHUNK_M = 500.0                  # target segment length
STEP_M = 25.0                    # resampling step for curvature


def load_settings(path):
    d = dict(highway_file="data/raw/nh65.geojson", black_spots_file="data/validation/black_spots_nh65.csv",
             projection_lat=17.3, urban_centres=DEFAULT_CENTRES)
    if os.path.exists(path):
        d.update({k: v for k, v in json.load(open(path, encoding="utf-8")).items() if not k.startswith("_")})
    return d


def set_projection(lat):
    """Flat-earth projection origin. Set to the road's average latitude (distances are metres)."""
    global LAT0
    LAT0 = float(lat)


# ---------------------------------------------------------------- geometry
def xy(lon, lat):
    return (math.radians(lon) * R_EARTH * math.cos(math.radians(LAT0)),
            math.radians(lat) * R_EARTH)


def hav_km(lat1, lon1, lat2, lon2):
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    h = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * 6371.0088 * math.asin(math.sqrt(h))


def bearing_deg(lat1, lon1, lat2, lon2):
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dl = math.radians(lon2 - lon1)
    y = math.sin(dl) * math.cos(p2)
    x = math.cos(p1) * math.sin(p2) - math.sin(p1) * math.cos(p2) * math.cos(dl)
    return (math.degrees(math.atan2(y, x)) + 360) % 360


def compass(deg):
    return ["N", "NE", "E", "SE", "S", "SW", "W", "NW"][int((deg + 22.5) // 45) % 8]


def resample(pts, step=STEP_M):
    """pts: [(x, y)] -> ([(x, y, s)], total_length)"""
    cum = [0.0]
    for i in range(1, len(pts)):
        cum.append(cum[-1] + math.dist(pts[i - 1], pts[i]))
    total = cum[-1]
    if total < 1e-6:
        return [(pts[0][0], pts[0][1], 0.0)], 0.0
    n = max(1, round(total / step))
    out, j = [], 0
    for k in range(n + 1):
        s = total * k / n
        while j < len(cum) - 2 and cum[j + 1] < s:
            j += 1
        seg = cum[j + 1] - cum[j]
        t = 0.0 if seg == 0 else (s - cum[j]) / seg
        out.append((pts[j][0] + (pts[j + 1][0] - pts[j][0]) * t,
                    pts[j][1] + (pts[j + 1][1] - pts[j][1]) * t, s))
    return out, total


def circ_radius(a, b, c):
    ab, bc, ca = math.dist(a, b), math.dist(b, c), math.dist(c, a)
    area2 = abs((b[0] - a[0]) * (c[1] - a[1]) - (c[0] - a[0]) * (b[1] - a[1]))
    if area2 < 1e-6:
        return 1e9
    return (ab * bc * ca) / (2 * area2)


class Grid:
    """Tiny spatial hash for point-in-radius counts."""

    def __init__(self, pts, cell=300.0):
        self.cell = cell
        self.g = defaultdict(list)
        for p in pts:
            self.g[(int(p[0] // cell), int(p[1] // cell))].append(p)

    def near(self, x, y, r):
        cx, cy, k = int(x // self.cell), int(y // self.cell), int(r // self.cell) + 1
        for i in range(cx - k, cx + k + 1):
            for j in range(cy - k, cy + k + 1):
                for p in self.g.get((i, j), ()):
                    if (p[0] - x) ** 2 + (p[1] - y) ** 2 <= r * r:
                        yield p

    def count(self, x, y, r):
        return sum(1 for _ in self.near(x, y, r))


# ---------------------------------------------------------------- tag parsing
def _int(v):
    m = re.search(r"\d+", str(v)) if v is not None else None
    return int(m.group()) if m else None


def _speed(v):
    n = _int(v)
    if n is None:
        return None
    return round(n * 1.609) if "mph" in str(v).lower() else n


def _flatten(c):
    if c and isinstance(c[0], (int, float)):
        yield c
    else:
        for x in c:
            yield from _flatten(x)


def load_points(path):
    """Any GeoJSON -> [(x, y, props)] (non-point geometries use their centroid)."""
    if not os.path.exists(path):
        return []
    gj = json.load(open(path, encoding="utf-8"))
    out = []
    for f in gj.get("features", []):
        c = (f.get("geometry") or {}).get("coordinates")
        if not c:
            continue
        flat = list(_flatten(c))
        lon = sum(p[0] for p in flat) / len(flat)
        lat = sum(p[1] for p in flat) / len(flat)
        x, y = xy(lon, lat)
        out.append((x, y, f.get("properties") or {}))
    return out


PED_HIGHWAY = {"bus_stop", "crossing"}
PED_AMENITY = {"school", "college", "university", "hospital", "clinic", "marketplace",
               "place_of_worship", "bus_station"}
SETTLEMENT = {"village", "town", "hamlet", "suburb", "neighbourhood", "city"}


# ---------------------------------------------------------------- main build
def build_segments(raw_path, optional_dir=None, crashes_path=None, centres=None):
    centres = DEFAULT_CENTRES if centres is None else centres
    gj = json.load(open(raw_path, encoding="utf-8"))
    ways = [(f["properties"], f["geometry"]["coordinates"]) for f in gj["features"]
            if f["geometry"]["type"] == "LineString" and len(f["geometry"]["coordinates"]) >= 2]

    key = lambda c: (round(c[0], 6), round(c[1], 6))
    starts = defaultdict(list)
    for i, (_, c) in enumerate(ways):
        starts[key(c[0])].append(i)

    segs, evidence = [], []          # evidence: roundabout centres + link-road ends
    for wi, (p, coords) in enumerate(ways):
        hw = p.get("highway", "")
        is_link = hw.endswith("_link")
        roundabout = p.get("junction") == "roundabout"
        lanes = _int(p.get("lanes"))
        oneway = p.get("oneway") == "yes"
        pts = [xy(lon, lat) for lon, lat in coords]
        rs, total = resample(pts)
        if total < 1.0:
            continue

        if is_link:
            for c in (coords[0], coords[-1]):
                evidence.append(xy(*c))
        if roundabout:
            evidence.append(xy(sum(c[0] for c in coords) / len(coords),
                               sum(c[1] for c in coords) / len(coords)))

        if total < 30:                # connector stubs: evidence kept above, not scored
            continue

        radii = []                    # (s, radius) at interior resampled points
        if not (is_link or roundabout) and len(rs) >= 5:
            for k in range(2, len(rs) - 2):
                radii.append((rs[k][2], circ_radius(rs[k - 2][:2], rs[k][:2], rs[k + 2][:2])))

        n = max(1, round(total / CHUNK_M))
        for j in range(n):
            a, b = total * j / n, total * (j + 1) / n
            sub = [q for q in rs if a - 1e-6 <= q[2] <= b + 1e-6]
            if len(sub) < 2:
                sub = [min(rs, key=lambda q: abs(q[2] - a)), min(rs, key=lambda q: abs(q[2] - b))]
            lonlat = [[round(math.degrees(q[0] / (R_EARTH * math.cos(math.radians(LAT0)))), 5),
                       round(math.degrees(q[1] / R_EARTH), 5)] for q in sub]
            mid = lonlat[len(lonlat) // 2]
            rad = [r for s, r in radii if a <= s <= b]
            min_r = min(min(rad), 5000.0) if rad else None
            nearest = min(((hav_km(c["lat"], c["lon"], mid[1], mid[0]), c) for c in centres),
                          key=lambda t: t[0], default=None)
            if nearest:
                dist, cen = nearest
                is_rural = dist > float(cen.get("radius_km", 25.0))
                cname = cen["name"]
                from_c = compass(bearing_deg(cen["lat"], cen["lon"], mid[1], mid[0]))
            else:
                dist, is_rural, cname, from_c = None, True, "", ""
            brg = bearing_deg(lonlat[0][1], lonlat[0][0], lonlat[-1][1], lonlat[-1][0])
            lane_drop = False
            if oneway and j == n - 1 and lanes:
                for nb in starts.get(key(coords[-1]), []):
                    if nb != wi:
                        nl = _int(ways[nb][0].get("lanes"))
                        if nl and nl < lanes:
                            lane_drop = True
            segs.append(dict(
                id=len(segs), way=p.get("@id", ""), name=p.get("name") or "",
                ref=p.get("ref", ""), highway=hw, oneway=oneway, lanes=lanes,
                maxspeed=_speed(p.get("maxspeed")), lit=p.get("lit"),
                surface=p.get("surface"), smoothness=p.get("smoothness"),
                bridge=p.get("bridge") not in (None, "no"), tunnel=p.get("tunnel") not in (None, "no"),
                construction=(hw == "construction"), roundabout=roundabout, is_link=is_link,
                foot=(p.get("foot") in ("yes", "designated") or p.get("sidewalk") not in (None, "no", "none")),
                length_m=round(b - a, 1), min_radius_m=None if min_r is None else round(min_r),
                lane_drop=lane_drop, lat=mid[1], lon=mid[0], coords=lonlat,
                centre=cname, dist_centre_km=None if dist is None else round(dist, 1), rural=is_rural,
                bearing=round(brg), heading=compass(brg),
                from_centre=from_c,
                crashes=0, killed=0, injured=0,
            ))

    meta = dict(n_ways=len(ways), has_junctions=False, has_pois=False, has_crashes=False,
                n_junction_pts=0, n_poi_pts=0, n_crashes=0)

    # --- conflict evidence from the highway file itself (links, roundabouts)
    egrid = Grid(evidence)
    jpts = load_points(os.path.join(optional_dir, "junctions.geojson")) if optional_dir else []
    pois = load_points(os.path.join(optional_dir, "pois.geojson")) if optional_dir else []
    jgrid = Grid([(x, y) for x, y, _ in jpts]) if jpts else None
    ped_pts, set_pts = [], []
    for x, y, pr in pois:
        if pr.get("highway") in PED_HIGHWAY or pr.get("amenity") in PED_AMENITY:
            ped_pts.append((x, y))
        if pr.get("place") in SETTLEMENT:
            set_pts.append((x, y))
    pgrid, sgrid = Grid(ped_pts), Grid(set_pts)
    meta.update(has_junctions=bool(jpts), has_pois=bool(pois),
                n_junction_pts=len(jpts), n_poi_pts=len(pois))

    for s in segs:
        x, y = xy(s["lon"], s["lat"])
        r = s["length_m"] / 2 + 120
        s["n_evidence"] = egrid.count(x, y, r)
        s["n_junction"] = jgrid.count(x, y, r) if jgrid else None
        s["n_ped_poi"] = pgrid.count(x, y, s["length_m"] / 2 + 200) if pois else None
        s["n_settle"] = sgrid.count(x, y, s["length_m"] / 2 + 500) if pois else None

    # --- optional police/iRAD crash records, snapped to the nearest segment
    if crashes_path and os.path.exists(crashes_path):
        samples = []
        for s in segs:
            for lon, lat in s["coords"]:
                samples.append((*xy(lon, lat), s["id"]))
        cgrid = Grid(samples, 200.0)
        n_ok = 0
        for row in csv.DictReader(open(crashes_path, encoding="utf-8-sig")):
            g = lambda *ks: next((row[k] for k in ks if k in row and row[k] not in ("", None)), None)
            try:
                lat, lon = float(g("lat", "latitude")), float(g("lon", "lng", "longitude"))
            except (TypeError, ValueError):
                continue
            cx, cy = xy(lon, lat)
            best = min(cgrid.near(cx, cy, 120), key=lambda q: (q[0] - cx) ** 2 + (q[1] - cy) ** 2,
                       default=None)
            if best is None:
                continue
            seg = segs[best[2]]
            seg["crashes"] += 1
            seg["killed"] += _int(g("killed", "fatalities", "deaths")) or 0
            seg["injured"] += _int(g("injured", "injuries")) or 0
            n_ok += 1
        meta.update(has_crashes=n_ok > 0, n_crashes=n_ok)
    return segs, meta
