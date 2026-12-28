"""Shared settings: projection, feature classes and zoom levels."""
import colorsys, math

import numpy as np
import shapely

# Local metres around the country's origin: x east, y north. Ellipsoidal (WGS84) Mercator,
# true scale at the origin's latitude, shifted so the origin is (0, 0). Mercator is conformal,
# so buildings keep their shape anywhere in the country; size drifts by cos(lat0)/cos(lat)
# (1.7% at Indonesia's southern edge), and the phone uses the same formula for GPS, so
# positions are exact. One origin per country: every region lands on the same grid.
A = 6_378_137.0
E = 0.0818191908426215  # WGS84 eccentricity


class Proj:
    def __init__(self, lon0, lat0):
        self.lon0, self.lat0 = lon0, lat0
        p0 = math.radians(lat0)
        self.k = A * math.cos(p0) / math.sqrt(1 - (E * math.sin(p0)) ** 2)  # metres per radian of longitude
        self.y0 = self._iso(p0)

    @staticmethod
    def _iso(phi):  # isometric latitude
        es = E * math.sin(phi)
        return math.log(math.tan(math.pi / 4 + phi / 2) * ((1 - es) / (1 + es)) ** (E / 2))

    def __call__(self, lon, lat):
        return (math.radians(lon - self.lon0) * self.k, (self._iso(math.radians(lat)) - self.y0) * self.k)

    def inv(self, x, y):
        t = math.exp(-(y / self.k + self.y0))
        phi = math.pi / 2 - 2 * math.atan(t)
        for _ in range(6):
            es = E * math.sin(phi)
            phi = math.pi / 2 - 2 * math.atan(t * ((1 - es) / (1 + es)) ** (E / 2))
        return (self.lon0 + math.degrees(x / self.k), math.degrees(phi))

    def arr(self, xy):
        """Nx2 array of lon/lat -> Nx2 metres, for shapely.transform."""
        lon, lat = np.radians(xy[:, 0] - self.lon0), np.radians(xy[:, 1])
        es = E * np.sin(lat)
        iso = np.log(np.tan(np.pi / 4 + lat / 2) * ((1 - es) / (1 + es)) ** (E / 2))
        return np.column_stack((lon * self.k, (iso - self.y0) * self.k))


# Road widths in metres, and the lowest zoom level that still shows each class.
ROADS = {
    "motorway": (14, "island"), "trunk": (12, "island"), "primary": (10, "island"),
    "motorway_link": (7, "area"), "trunk_link": (7, "area"), "primary_link": (7, "area"),
    "secondary": (8, "area"), "secondary_link": (6, "area"), "tertiary": (7, "area"),
    "tertiary_link": (5, "area"), "residential": (5, "area"), "unclassified": (5, "area"),
    "living_street": (4, "street"), "service": (3.5, "street"), "pedestrian": (4, "street"),
    "footway": (1.8, "street"), "path": (1.5, "street"), "cycleway": (2, "street"),
}
MAJOR = {"motorway", "trunk", "primary", "secondary", "motorway_link", "trunk_link", "primary_link"}

GREEN = {
    "leisure": {"park", "garden", "nature_reserve", "golf_course", "pitch", "playground", "recreation_ground"},
    "landuse": {"grass", "forest", "recreation_ground", "meadow", "village_green", "cemetery"},
    "natural": {"wood", "scrub", "grassland", "heath", "wetland"},
}
# Green areas that get trees. Fields, lawns and pitches stay open.
WOODED = {
    "leisure": {"park", "garden", "nature_reserve"},
    "landuse": {"forest", "cemetery"},
    "natural": {"wood", "scrub"},
}
WATER = {"natural": {"water", "bay"}, "waterway": {"riverbank", "dock"}, "landuse": {"reservoir", "basin"}}

# The levels of the 2D map (flat.py): first and last zoom. A block is made of whole tiles of the first.
FLAT = {"wide": (8, 11), "near": (12, 14)}

# Default heights (m) by building type when OSM has no height or levels.
HEIGHT = {"house": 7, "detached": 7, "terrace": 9, "residential": 36, "apartments": 36,
          "commercial": 24, "office": 30, "retail": 10, "industrial": 12, "warehouse": 12,
          "school": 15, "hospital": 30, "hotel": 40, "church": 14, "mosque": 14, "temple": 10,
          "garage": 4, "shed": 3, "roof": 5, "carport": 3}
DEFAULT_HEIGHT = 10

import re

# Building looks. The phone draws windows and floors from these with a shader, so they cost no geometry.
STYLES = ["tower", "office", "residential", "hdb", "house", "industrial", "civic"]
INDUSTRIAL = {"industrial", "warehouse", "factory", "manufacture", "hangar", "storage_tank", "service"}
CIVIC = {"school", "hospital", "church", "mosque", "temple", "civic", "public", "government", "university",
         "college", "kindergarten", "museum", "train_station", "transportation", "stadium", "sports_hall"}
HOUSE = {"house", "detached", "semidetached_house", "terrace", "bungalow", "shophouse", "hut", "cabin"}
OFFICE = {"commercial", "office", "retail", "hotel", "mall", "supermarket"}
RESIDENTIAL = {"apartments", "residential", "dormitory"}
HDB_NAME = re.compile(r"^(blk|block)\s*\d", re.I)


# Things mapped as a building or a part of one that nobody lives or works in: they get no windows
SOLID = {"storage_tank", "tank", "silo", "digester", "transformer_tower", "water_tower", "bunker", "ruins", "tomb", "shrine", "monument",
         "wall", "gate", "gatehouse", "column", "pillar", "steps", "balcony", "bridge", "garage", "garages", "shed", "toilets", "guardhouse",
         "construction", "stable", "sty", "barn", "cowshed", "tent", "elevator", "chimney", "greenhouse"}
OPEN = {"roof", "canopy", "carport"}
MADE = {"tower", "chimney", "storage_tank", "silo", "water_tower", "water_tank", "gasometer", "mast", "lighthouse", "cooling_tower", "obelisk",
        "cross", "monitoring_station", "crane", "bunker_silo", "wastewater_plant", "pumping_station", "ventilation_shaft"}


def finished(tags):
    """A building site is drawn as what is being built, once the map says what that is: map notes of it live on for years."""
    if tags.get("building") != "construction":
        return tags
    levels = _number(tags.get("building:levels")) or 0
    kind = tags.get("construction") or tags.get("construction:building")
    if kind not in ("roof", "parking") and kind not in HOUSE | CIVIC | INDUSTRIAL | OFFICE | RESIDENTIAL:
        if not kind and not levels:
            return tags
        kind = "apartments" if levels > 4 else "yes"
    return {**{k.k: k.v for k in tags}, "building": kind} if not isinstance(tags, dict) else {**tags, "building": kind}


# What some mappers write as the kind of building is a use of it
MEANT = {"fire_station": "fire_station", "police": "police", "police_station": "police", "library": "library", "townhall": "townhall", "town_hall": "townhall",
         "courthouse": "courthouse", "clinic": "clinic", "community_centre": "community_centre", "community_center": "community_centre", "village_hall": "community_centre",
         "marketplace": "marketplace", "market": "marketplace"}


def meant(tags):
    """The tags of a building, with its use where such things are looked for."""
    use = MEANT.get(tags.get("building"))
    return {**{"amenity": use}, **(tags if isinstance(tags, dict) else {k.k: k.v for k in tags}), "building": "public"} if use else tags


def windowless(tags):
    """"open": a roof on posts, "plain": walls without windows, None: an ordinary building."""
    b = tags.get("building") or tags.get("building:part") or "yes"
    if b in OPEN or tags.get("amenity") == "shelter" or tags.get("wall") == "no":
        return "open"
    if (b in SOLID or tags.get("man_made") in MADE or tags.get("tourism") == "artwork" or tags.get("historic") in ("monument", "memorial", "tomb", "ruins")
            or tags.get("building:levels") == "0" or tags.get("power") in ("substation", "generator", "transformer")):
        return "plain"
    return None


def _number(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def buried(tags):
    """Is this building under the ground? Metro stations are mapped as buildings, with their whole outline. A layer below
    0 alone does not say so: houses down a slope and stations under a bridge have it too."""
    where, layer = tags.get("location"), _number(tags.get("layer")) or 0
    if where:
        return where == "underground"
    levels, below = _number(tags.get("building:levels")), _number(tags.get("building:levels:underground")) or 0
    station = tags.get("building") == "train_station" or tags.get("railway") == "station" or tags.get("station") == "subway"
    return layer < 0 and (levels == 0 or (levels is None and below > 0) or (layer <= -2 and station))


ENTRANCE = 4.5  # metres


def entrance(tags, area):
    """The height of a metro entrance, or None when it is a station above the ground. For a building beside a `subway_entrance`."""
    if (tags.get("building") not in ("train_station", "subway_entrance", "transportation") or area > 1500
            or "station" in (tags.get("railway"), tags.get("public_transport")) or (_number(tags.get("layer")) or 0) > 0
            or (_number(tags.get("building:levels")) or 0) > 1):
        return None
    h = parse_metres(tags.get("height"))
    return ENTRANCE if h is None or h < 2 else h if h <= 8 else None


class Doors:
    """Where people go down to a metro, for looking up which buildings stand over one."""
    REACH = 10  # metres

    def __init__(self):
        self.at = {}

    def add(self, x, y):
        self.at.setdefault((x // 50, y // 50), []).append((x, y))

    def by(self, g):
        x0, y0, x1, y1 = (v // 50 for v in g.buffer(self.REACH).bounds)
        return any(g.distance(shapely.Point(p)) <= self.REACH for i in range(int(x0), int(x1) + 1) for j in range(int(y0), int(y1) + 1)
                   for p in self.at.get((i, j), ()))


def building_style(tags, h):
    b = tags.get("building") or tags.get("building:part") or "yes"
    who = (tags.get("operator", "") + " " + tags.get("owner", "")).lower()
    if (b in RESIDENTIAL or b == "yes") and ("housing & development" in who or "housing and development" in who
                                             or HDB_NAME.match(tags.get("name", "")) or tags.get("residential") == "HDB"):
        return "hdb"
    if b in INDUSTRIAL:
        return "industrial"
    if b in CIVIC:
        return "civic"
    if b in RESIDENTIAL:  # tall flats have painted walls and punched windows, not glass
        return "residential"
    if h >= 40:
        return "tower"
    if b in HOUSE:
        return "house"
    if b in OFFICE:
        return "office"
    return "house" if h <= 12 else "office"


CSS = {"white": "#f4f2ee", "black": "#2a2a2a", "grey": "#8e8e8e", "gray": "#8e8e8e", "silver": "#c0c0c0",
       "red": "#b5483b", "maroon": "#7a2e26", "brown": "#8a5a3c", "orange": "#d9804a", "yellow": "#e8cf6a",
       "beige": "#e3d6bd", "cream": "#efe6cf", "green": "#6f8f5a", "blue": "#5b7fa6", "lightblue": "#a9c6de",
       "darkgray": "#5c5c5c", "lightgray": "#cfcfcf", "pink": "#e8b4b8", "tan": "#cdb391"}
HEX = re.compile(r"^#?([0-9a-fA-F]{6}|[0-9a-fA-F]{3})$")


def colour(v):
    """OSM colour tag -> '#rrggbb' or None."""
    if not v:
        return None
    v = v.strip().lower().split(";")[0]
    if v in CSS:
        return CSS[v]
    m = HEX.match(v)
    if not m:
        return None
    h = m.group(1)
    h = "".join(c * 2 for c in h) if len(h) == 3 else h
    # Mappers often tag pure web colours (#ff3333 roofs). Real paint and tile are duller: cap
    # saturation and brightness, keep the hue.
    hue, sat, val = colorsys.rgb_to_hsv(*(int(h[k:k + 2], 16) / 255 for k in (0, 2, 4)))
    sat = min(sat, 0.55)
    r, g, b = colorsys.hsv_to_rgb(hue, sat, min(val, 0.78) if sat > 0.35 else val)  # whites stay white
    return "#%02x%02x%02x" % (round(r * 255), round(g * 255), round(b * 255))


def roof_colour(v):
    """The same for a roof. A red one is of clay tiles: a warm, darker red, not the pink that a toned-down web red gives."""
    c = colour(v)
    if not c:
        return None
    hue, sat, val = colorsys.rgb_to_hsv(*(int(c[k:k + 2], 16) / 255 for k in (1, 3, 5)))
    if sat < 0.4 or 0.05 < hue < 0.95:
        return c
    return "#%02x%02x%02x" % tuple(round(x * 255) for x in colorsys.hsv_to_rgb(0.035, 0.68, min(val, 0.64)))


def parse_metres(v):
    if not v:
        return None
    try:
        x = float(v.lower().replace("m", "").strip().split()[0].replace(",", "."))
        return x if 0 <= x <= 1000 else None  # also drops nan
    except (ValueError, IndexError):
        return None


def min_height(tags):
    m = parse_metres(tags.get("min_height"))
    if m is not None:
        return m
    lv = tags.get("building:min_level")
    try:
        return float(lv) * 3.2 if lv else 0.0
    except ValueError:
        return 0.0


ROOF_SHAPES = {"flat", "gabled", "hipped", "pyramidal", "skillion", "dome", "half-hipped", "mansard", "gambrel", "onion", "round"}


def roof(tags):
    """(shape, height in m or None). Shapes we can't build yet fall back to close ones."""
    sh = (tags.get("roof:shape") or "").lower()
    sh = {"half-hipped": "hipped", "mansard": "hipped", "gambrel": "gabled", "onion": "dome", "round": "gabled"}.get(sh, sh)
    rh = parse_metres(tags.get("roof:height"))
    if rh is None and tags.get("roof:levels"):
        try:
            rh = float(tags["roof:levels"]) * 2.5
        except ValueError:
            pass
    return (sh if sh in ROOF_SHAPES else None, rh)


ORDER = ["island", "area", "street"]  # coarse to fine


def level_rank(name):
    return ORDER.index(name)


# Zoom levels. tile = tile size (m); block = tiles per side in one download archive.
LODS = {
    "island": {"tile": 16000, "block": 4, "simplify": 6.0, "min_height": 30, "min_footprint": 400,
               "min_area": 20000},
    "area": {"tile": 2000, "block": 4, "simplify": 1.5, "min_height": 0, "min_footprint": 60,
             "min_area": 500},
    "street": {"tile": 500, "block": 8, "simplify": 0.3, "min_height": 0, "min_footprint": 0,
               "min_area": 0, "urban_min_buildings": 25},
}


def parse_height(tags):
    """Height in metres from OSM tags, or None."""
    v = parse_metres(tags.get("height") or tags.get("building:height"))  # junk like "m" or "" is None
    if v is not None and v >= 1:
        return v
    lv = tags.get("building:levels")
    if lv:
        try:
            n = float(lv.split(";")[0])
            if 0 < n < 200:
                return n * 3.2 + 1.5
        except ValueError:
            pass
    return None
