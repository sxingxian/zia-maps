"""Shared settings: projection, feature classes and zoom levels."""
import math

# Local metres around the country's centre: x east, y north.
# shortcut: equirectangular is fine for small countries (SG error < 0.1%).
# Large countries (ID, MY) need a per-country transverse Mercator before rollout.
class Proj:
    def __init__(self, lon0, lat0):
        self.lon0, self.lat0 = lon0, lat0
        self.kx = math.cos(math.radians(lat0)) * 111_320.0
        self.ky = 110_540.0

    def __call__(self, lon, lat):
        return ((lon - self.lon0) * self.kx, (lat - self.lat0) * self.ky)

    def arr(self, xy):
        """Nx2 array of lon/lat -> Nx2 metres, for shapely.transform."""
        return (xy - (self.lon0, self.lat0)) * (self.kx, self.ky)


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
WATER = {"natural": {"water", "bay"}, "waterway": {"riverbank", "dock"}, "landuse": {"reservoir", "basin"}}

# Default heights (m) by building type when OSM has no height or levels.
HEIGHT = {"house": 7, "detached": 7, "terrace": 9, "residential": 36, "apartments": 36,
          "commercial": 24, "office": 30, "retail": 10, "industrial": 12, "warehouse": 12,
          "school": 15, "hospital": 30, "hotel": 40, "church": 14, "mosque": 14, "temple": 10,
          "garage": 4, "shed": 3, "roof": 5, "carport": 3}
DEFAULT_HEIGHT = 10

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
    h = tags.get("height") or tags.get("building:height")
    if h:
        try:
            v = float(h.lower().replace("m", "").strip().split()[0])
            if 1 <= v <= 1000:
                return v
        except ValueError:
            pass
    lv = tags.get("building:levels")
    if lv:
        try:
            n = float(lv.split(";")[0])
            if 0 < n < 200:
                return n * 3.2 + 1.5
        except ValueError:
            pass
    return None
