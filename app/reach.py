"""Upstream/downstream reach polygons from the OpenStreetMap waterway
centreline nearest the site (generic, no per-site data).

OSM waterway ways are digitised in flow direction, so nodes before the
point nearest the site are upstream and nodes after it are downstream.
Each reach polyline (trimmed to the AOI radius) is buffered into a
polygon. Any failure returns None and the caller falls back to the
labelled principal-axis proxy. Results are cached in memory.
Attribution: © OpenStreetMap contributors, ODbL.
"""
from __future__ import annotations
import math
import os

OVERPASS_ENDPOINTS = ["https://overpass.kumi.systems/api/interpreter",
                      "https://overpass-api.de/api/interpreter"]
OSM_API_MAP = "https://api.openstreetmap.org/api/0.6/map"
USER_AGENT = "satellite-change-detection-assistant/0.3 (Topcoder research)"
_cache: dict[tuple, dict | None] = {}


def _to_m(lat, lon, lat0, lon0):
    return ((lon - lon0) * 111_320.0 * math.cos(math.radians(lat0)),
            (lat - lat0) * 111_320.0)


def _to_ll(x, y, lat0, lon0):
    return [lon0 + x / (111_320.0 * math.cos(math.radians(lat0))),
            lat0 + y / 111_320.0]


def _buffer_polygon(pts_m, half_width_m, lat0, lon0):
    """Polygon ring [[lon,lat],...] around a polyline (metres, local)."""
    if len(pts_m) < 2:
        return None
    left, right = [], []
    for i, (x, y) in enumerate(pts_m):
        x1, y1 = pts_m[max(0, i - 1)]
        x2, y2 = pts_m[min(len(pts_m) - 1, i + 1)]
        dx, dy = x2 - x1, y2 - y1
        norm = math.hypot(dx, dy) or 1.0
        nx, ny = -dy / norm * half_width_m, dx / norm * half_width_m
        left.append(_to_ll(x + nx, y + ny, lat0, lon0))
        right.append(_to_ll(x - nx, y - ny, lat0, lon0))
    return left + right[::-1]


def _trim(pts_m, max_len_m, from_end=False):
    pts = list(reversed(pts_m)) if from_end else list(pts_m)
    out, total = [pts[0]], 0.0
    for a, b in zip(pts, pts[1:]):
        total += math.hypot(b[0] - a[0], b[1] - a[1])
        out.append(b)
        if total >= max_len_m:
            break
    return list(reversed(out)) if from_end else out


def reaches_from_way(geometry, lat, lon, radius_m):
    """geometry: [{lat,lon},...] in flow direction -> reach dict or None."""
    pts = [_to_m(p["lat"], p["lon"], lat, lon) for p in geometry]
    if len(pts) < 2:
        return None
    # nearest segment projection of the site point (origin in local m)
    best = None
    for i, (a, b) in enumerate(zip(pts, pts[1:])):
        dx, dy = b[0] - a[0], b[1] - a[1]
        seg2 = dx * dx + dy * dy or 1.0
        t = max(0.0, min(1.0, -(a[0] * dx + a[1] * dy) / seg2))
        px, py = a[0] + t * dx, a[1] + t * dy
        dist = math.hypot(px, py)
        if best is None or dist < best[0]:
            best = (dist, i, (px, py))
    dist, idx, split = best
    if dist > max(500.0, radius_m):
        return None
    upstream = _trim(pts[: idx + 1] + [split], radius_m, from_end=True)
    downstream = _trim([split] + pts[idx + 1:], radius_m)
    half = min(300.0, max(75.0, radius_m * 0.15))
    up_poly = _buffer_polygon(upstream, half, lat, lon)
    down_poly = _buffer_polygon(downstream, half, lat, lon)
    if not up_poly or not down_poly:
        return None
    return {"upstream_polygon": up_poly, "downstream_polygon": down_poly,
            "upstream_polyline_m": upstream, "downstream_polyline_m": downstream,
            "centreline_distance_m": round(dist, 1),
            "buffer_half_width_m": half,
            "upstream_points": len(upstream), "downstream_points": len(downstream)}


def _ways_from_osm_api(lat, lon, radius_m):
    """Waterway ways near the site from the official OSM API map call."""
    import xml.etree.ElementTree as ET
    from .raster import _client, bbox_for
    fetch_radius = min(radius_m, 800)
    bbox = bbox_for(lat, lon, fetch_radius)
    url = OSM_API_MAP + "?bbox=" + ",".join(str(round(x, 6)) for x in bbox)
    with _client(timeout=40.0) as client:
        resp = client.get(url, headers={"User-Agent": USER_AGENT})
    resp.raise_for_status()
    root = ET.fromstring(resp.content)
    nodes = {n.get("id"): (float(n.get("lat")), float(n.get("lon")))
             for n in root.iter("node")}
    ways = []
    for way in root.iter("way"):
        tags = {t.get("k"): t.get("v") for t in way.iter("tag")}
        if tags.get("waterway") not in ("river", "stream", "canal"):
            continue
        geom = [{"lat": nodes[nd.get("ref")][0], "lon": nodes[nd.get("ref")][1]}
                for nd in way.iter("nd") if nd.get("ref") in nodes]
        if len(geom) >= 2:
            ways.append({"id": way.get("id"), "name": tags.get("name"),
                         "geometry": geom})
    return ways


def _ways_from_overpass(lat, lon, radius_m):
    from .raster import _client
    query = (f'[out:json][timeout:25];(way["waterway"="river"]'
             f'(around:{int(radius_m)},{lat},{lon});'
             f'way["waterway"="stream"](around:{int(radius_m)},{lat},{lon});'
             f'way["waterway"="canal"](around:{int(radius_m)},{lat},{lon});'
             f');out geom;')
    last = None
    for endpoint in OVERPASS_ENDPOINTS:
        try:
            with _client(timeout=30.0) as client:
                resp = client.post(endpoint, data={"data": query},
                                   headers={"User-Agent": USER_AGENT})
            resp.raise_for_status()
            return [{"id": el.get("id"),
                     "name": (el.get("tags") or {}).get("name"),
                     "geometry": el.get("geometry") or []}
                    for el in resp.json().get("elements", [])]
        except Exception as exc:            # banned/slow mirror: try next
            last = exc
    raise last



def _same_point(a, b, tol=1e-5):
    return abs(a["lat"] - b["lat"]) <= tol and abs(a["lon"] - b["lon"]) <= tol


def stitch_ways(ways, seed):
    """Extend a waterway centreline across connected OSM ways.

    OSM rivers are split into many short ways; the reach upstream and
    downstream of a site usually spans several. Ways are joined by
    matching endpoints (flow direction preserved), up to 40 joins.
    """
    geom = list(seed["geometry"])
    used = {seed["id"]}
    for _ in range(40):
        grew = False
        for way in ways:
            if way["id"] in used or len(way["geometry"]) < 2:
                continue
            g = way["geometry"]
            if _same_point(g[0], geom[-1]):          # continues downstream
                geom.extend(g[1:]); used.add(way["id"]); grew = True
            elif _same_point(g[-1], geom[0]):        # continues upstream
                geom = g[:-1] + geom; used.add(way["id"]); grew = True
        if not grew:
            break
    return geom

def fetch_reaches(lat, lon, radius_m):
    """Nearest OSM waterway reaches, or None (offline/failure/no way)."""
    if os.environ.get("SATASSIST_OFFLINE", "").lower() in ("1", "true", "yes"):
        return None
    key = (round(lat, 5), round(lon, 5), radius_m)
    if key in _cache:
        return _cache[key]
    result = None
    for fetcher in (_ways_from_osm_api, _ways_from_overpass):
        try:
            ways = fetcher(lat, lon, radius_m)
            candidates = []
            for way in ways:
                reach = reaches_from_way(stitch_ways(ways, way),
                                         lat, lon, radius_m)
                if reach:
                    reach["osm_way_id"] = way["id"]
                    reach["waterway_name"] = way["name"]
                    candidates.append(reach)
            if candidates:
                candidates.sort(key=lambda r: r["centreline_distance_m"])
                result = candidates[0]
                result["source"] = ("OpenStreetMap waterway centreline "
                                    f"({fetcher.__name__}), ODbL")
                break
        except Exception:
            continue
    _cache[key] = result
    return result


def _segment_distance(px, py, a, b):
    dx, dy = b[0]-a[0], b[1]-a[1]
    seg2 = dx*dx + dy*dy or 1.0
    t = max(0.0, min(1.0, ((px-a[0])*dx + (py-a[1])*dy)/seg2))
    return ((px-(a[0]+t*dx))**2 + (py-(a[1]+t*dy))**2) ** 0.5


def reach_masks(reach, bbox, shape, lat, lon):
    """Rasterise reaches by distance-to-centreline, not polygon fill.

    Buffered polygons around a meandering centreline self-intersect and
    ray-casting then drops whole downstream lobes (observed: downstream
    water exactly 0 ha at sites with a clear downstream river). Distance
    to the polyline segments is robust to bends. Returns
    (upstream_mask, downstream_mask) or (None, None).
    """
    import numpy as np
    up_line = reach.get("upstream_polyline_m")
    down_line = reach.get("downstream_polyline_m")
    if not up_line or not down_line:
        return None, None
    h, w = shape
    xs = bbox[0] + (np.arange(w)+0.5)*(bbox[2]-bbox[0])/w
    ys = bbox[3] - (np.arange(h)+0.5)*(bbox[3]-bbox[1])/h
    xx, yy = np.meshgrid(xs, ys)
    px = (xx-lon)*111_320.0*math.cos(math.radians(lat))
    py = (yy-lat)*111_320.0
    half = reach.get("buffer_half_width_m", 150.0)
    def mask_for(line):
        d = np.full(shape, np.inf)
        for a, b in zip(line, line[1:]):
            # vectorised point-segment distance per segment
            dx, dy = b[0]-a[0], b[1]-a[1]
            seg2 = dx*dx+dy*dy or 1.0
            t = np.clip(((px-a[0])*dx+(py-a[1])*dy)/seg2, 0.0, 1.0)
            d = np.minimum(d, np.hypot(px-(a[0]+t*dx), py-(a[1]+t*dy)))
        return d <= half
    return mask_for(up_line), mask_for(down_line)
