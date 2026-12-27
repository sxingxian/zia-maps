"""What a building is for, when its own tags do not say it.

Most buildings are mapped as `building=yes`. What they are for stands beside that (`amenity=place_of_worship`), on a point
inside, on the grounds around them (a school with ten buildings), or, for Singapore, in the government's land use plan.
"""
import math
import re

import shapely

from geo import OPEN, building_style, parse_height, parse_metres

PLAIN = {"yes", "building", "public", "civic", "religious", "residential", "commercial", "construction", "house"}  # may be a church all the same
VAGUE = {"yes", "building"}
WORSHIP = {"church": "christian", "chapel": "christian", "cathedral": "christian", "basilica": "christian", "kingdom_hall": "christian",
           "wayside_chapel": "christian", "mosque": "muslim", "synagogue": "jewish", "gurdwara": "sikh", "pagoda": "buddhist", "stupa": "buddhist",
           "temple": None, "shrine": None, "monastery": None, "religious": None}

# What the value of a tag makes of a building. Heights are for those nobody measured.
SERVES = {
    "amenity": {**dict.fromkeys(("school", "college", "university", "kindergarten", "childcare"), "school"),
                **dict.fromkeys(("hospital", "clinic", "nursing_home"), "hospital"),
                **dict.fromkeys(("police", "fire_station", "townhall", "courthouse", "library", "community_centre", "theatre", "arts_centre", "social_facility",
                                 "public_building", "events_venue", "crematorium", "conference_centre"), "civic"),
                **dict.fromkeys(("restaurant", "cafe", "fast_food", "bank", "pub", "bar", "food_court", "marketplace", "cinema", "pharmacy", "post_office"), "retail"),
                "parking": "parking", "bus_station": "transportation"},
    "leisure": {**dict.fromkeys(("sports_hall", "sports_centre", "ice_rink", "swimming_pool", "bowling_alley"), "sports_hall"), "stadium": "stadium"},
    "tourism": {"hotel": "hotel", "hostel": "hotel", "museum": "museum", "gallery": "museum"},
    "aeroway": {"hangar": "hangar", "terminal": "transportation"},
    "man_made": {"works": "industrial"},
}
AROUND = {**{("amenity", k): v for k, v in SERVES["amenity"].items() if v in ("school", "hospital") or k in ("police", "fire_station")},
          ("landuse", "industrial"): "industrial", ("landuse", "commercial"): "office", ("landuse", "retail"): "retail"}
# Singapore's Master Plan (URA)
PLAN = {"PLACE OF WORSHIP": "worship", "EDUCATIONAL INSTITUTION": "school", "HEALTH & MEDICAL CARE": "hospital", "CIVIC & COMMUNITY INSTITUTION": "civic",
        "HOTEL": "hotel", "BUSINESS 1": "industrial", "BUSINESS 2": "industrial", "COMMERCIAL": "office"}
METRES = {"school": 14, "hospital": 18, "hotel": 20, "parking": 12, "sports_hall": 11, "hangar": 12}

SAYS = [("muslim", r"\b(masjid|mosque|surau|musholl?a|mus?alla|moschee|mosqu[ée]e|mezquita|cami|camii)\b"),
        ("sikh", r"\b(gurdwara|gurudwara|sikh)\b"), ("jewish", r"\b(synagog\w*|shul|beit knesset)\b"),
        ("christian", r"\b(church|chapel|cathedral|basilica|bethesda|bethel|gospel|methodist|presbyterian|baptist|lutheran|anglican|evangelical|adventist|assembly of god|christ|"
                      r"[ée]glise|chapelle|kirche|kapelle|iglesia|capilla|catedral|igreja|chiesa|kerk|gereja|ko[śs]ci[óo][łl])\b|教堂|教会|教會|礼拜堂|禮拜堂|교회|성당"),
        ("hindu", r"\b(sri|shri|shree|mandir|kovil|koil|devasthanam|amman|murugan|ganesh\w*|vinayag\w*|krishnan|shiva|sivan|pura)\b"),
        ("buddhist", r"\b(buddh\w*|wat|vihara|zen|dharma)\b|寺|佛|精舍|절$"),
        ("taoist", r"\b(tao\w*|temple|miao|keng|kong|bio|beo)\b|宫|宮|庙|廟|觀|壇|坛|殿|祠|堂")]
SURE = re.compile(r"\b(church|chapel|cathedral|masjid|mosque|surau|gurdwara|synagogue)\b(?! *(street|st|road|rd|lane|view|hill|square|school|gate|park|hall|court|house|walk|end|farm|cottage))", re.I)
ORTHODOX = re.compile(r"orthodox|greek_catholic|coptic|russian|serbian|georgian|armenian|ethiopian")


def faith(name):
    return next((f for f, words in SAYS if re.search(words, name, re.I)), None)


def look(religion, tags, code, lat):
    """Which of the shapes in shapes.py a place of worship gets, or None. They follow the custom of the country."""
    r = (religion or "").split(";")[0].strip()
    d = tags.get("denomination", "")
    b = tags.get("building")
    if r == "christian":
        return "orthodox" if ORTHODOX.search(d) else "church"
    if r == "muslim":
        return "mosque"
    if r == "sikh":
        return "gurdwara"
    if r == "jewish":
        return "synagogue"
    if r == "hindu":
        return "tiers" if code in ("NP", "ID") else "shikhara" if code in ("IN", "PK", "BD") and lat > 20.5 else "gopuram"
    if r in ("buddhist", "taoist", "shinto", "confucian", "chinese_folk", "vietnamese_folk", "caodaism", "tenrikyo") or b in ("temple", "shrine", "pagoda", "stupa"):
        if b == "stupa" or r == "buddhist" and code == "LK" or b == "pagoda" and code == "MM":
            return "stupa"
        if code in ("TH", "LA", "KH", "MM") or "theravada" in d and code in ("SG", "MY"):
            return "wat"
        if code in ("NP", "BT"):
            return "tiers"
        if code in ("JP", "KR", "KP"):
            return "japanese"
        if code in ("CN", "TW", "HK", "MO", "SG", "MY", "VN", "ID", "BN", "PH", "MN") or r in ("taoist", "chinese_folk", "confucian"):
            return "chinese"
        return "gopuram" if code == "IN" and r not in ("buddhist",) else None
    return None


class Uses:
    """Gathers what an OSM file says around its buildings, then settles what each one is."""

    def __init__(self, proj, code=""):
        self.p, self.code = proj, code or ""
        self.spots, self.grounds, self.pumps = [], [], []

    def node(self, t, x, y):
        if t.get("amenity") == "place_of_worship":
            self.spots.append((shapely.Point(x, y), t.get("religion"), t.get("denomination", "")))
        elif t.get("amenity") == "fuel":
            self.pumps.append(shapely.Point(x, y))

    @staticmethod
    def is_ground(t):
        return (t.get("amenity") in ("place_of_worship", "fuel") or t.get("landuse") == "religious" or t.get("leisure") in ("stadium", "sports_centre")
                or any(t.get(k) == v for k, v in AROUND))

    def ground(self, t, g):
        if t.get("amenity") == "fuel":
            self.pumps.append(g)
            return
        if t.get("amenity") == "place_of_worship" or t.get("landuse") == "religious":
            kind = "worship"
        elif t.get("leisure") in ("stadium", "sports_centre"):
            kind = "sport"
        else:
            kind = next(v for (k, x), v in AROUND.items() if t.get(k) == x)
        self.grounds.append((g, kind, t.get("religion") or faith(t.get("name", "")), t.get("denomination", "")))

    def note(self, t, rec):
        """Keep with a building what is needed to settle it."""
        b = t.get("building")
        if b in OPEN:
            rec["_"] = {"fuel": t.get("amenity") == "fuel"}
        elif b in PLAIN or b in WORSHIP or b in ("stadium", "grandstand", "sports_hall", "sports_centre", "hangar", "riding_hall", "parking"):
            keys = ("building", "name", "amenity", "leisure", "tourism", "shop", "office", "craft", "healthcare", "aeroway", "man_made", "industrial", "religion",
                    "denomination", "building:levels", "covered", "sport", "operator", "owner", "residential")
            rec["_"] = {k: t.get(k) for k in keys if t.get(k)} | {"known": parse_height(t) is not None, "tall": (parse_metres(t.get("height")) or 0) >= 3}
        return rec

    def settle(self, buildings, plan=()):
        """Give the buildings [(record, shape)] their use: `u` for the ones with a shape of their own, and a fitting look and height."""
        self.fuel(buildings)
        grounds = self.grounds + [(g, PLAN[k], None, "") for g, k in plan if k in PLAN]
        at = shapely.points([g.representative_point().coords[0] for _, g in buildings]) if buildings else []
        tree = shapely.STRtree([g for g, *_ in grounds])
        on = {}
        if len(buildings) and grounds:
            for i, k in zip(*tree.query(at, predicate="within")):
                on.setdefault(int(i), []).append(int(k))
        spot = {}
        if self.spots and len(buildings):
            for k, i in zip(*shapely.STRtree([g for _, g in buildings]).query([q for q, _, _ in self.spots], predicate="within")):
                spot[int(i)] = self.spots[int(k)]
        holy, wait = {}, {}
        for i, (rec, g) in enumerate(buildings):
            t = rec.get("_")
            if t is None:
                continue
            own = self.own(t)
            here = [grounds[k] for k in on.get(i, ())]
            if own == "worship" or own is None and t["building"] in VAGUE and SURE.search(t.get("name", "")):
                near = [x for x in here if x[1] == "worship"]
                holy[i] = t.get("religion") or WORSHIP.get(t["building"]) or faith(t.get("name", "")) or next((x[2] for x in near if x[2]), None), \
                    t.get("denomination") or next((x[3] for x in near if x[3]), "")
                continue
            if own is None and t["building"] in VAGUE and i in spot and 60 < g.area < 3000 and self.storeys(t) <= 4:
                holy[i] = spot[i][1], spot[i][2]
                continue
            if own is None and t["building"] in VAGUE:
                k = next((k for k in on.get(i, ()) if grounds[k][1] == "worship"), None)
                if k is not None:  # of a temple's many buildings the largest is the temple
                    wait.setdefault(k, []).append(i)
                    own = "civic"
                    if not t["known"]:
                        rec["h"] = min(rec["h"], 7)
                else:
                    near = [x for x in here if x[1] != "sport"]
                    own = min(near, key=lambda x: x[0].area)[1] if near and g.area > 60 else None
            self.make(rec, t, own, g, here)
        taken = {k for i in holy for k in on.get(i, ())}
        for k, them in wait.items():
            i = max(them, key=lambda i: buildings[i][1].area)
            t = buildings[i][0]["_"]
            if k not in taken and buildings[i][1].area > 50:
                holy[i] = grounds[k][2] or faith(t.get("name", "")), grounds[k][3]
                taken.update(on[i])
        for i, (religion, sect) in holy.items():
            rec, g = buildings[i]
            t = rec["_"]
            shape = look(religion, {**t, "denomination": sect}, self.code, self.p.inv(*g.centroid.coords[0])[1]) if g.area > 5 else None
            rec["s"] = "civic"
            if shape:
                rec["u"] = shape
                rec["n"] = self.storeys(t)
                if not t["tall"]:
                    rec["h"] = 0  # shapes.py knows how high such a place is for its size
            elif not t["known"]:
                rec["h"] = 9.0
        for rec, _ in buildings:
            rec.pop("_", None)

    def fuel(self, buildings):
        """The roof over the pumps of a petrol station."""
        roofs = [(rec, g, rec.pop("_")["fuel"]) for rec, g in buildings if "fuel" in rec.get("_", ())]
        near = set(shapely.STRtree([g for _, g, _ in roofs]).query(self.pumps, predicate="intersects")[1].tolist()) if roofs and self.pumps else ()
        for i, (rec, g, own) in enumerate(roofs):
            if (own or i in near) and g.area > 60:
                rec["u"] = "fuel"

    @staticmethod
    def storeys(t):
        try:
            return float(t.get("building:levels", "0").split(";")[0])
        except ValueError:
            return 0

    @staticmethod
    def own(t):
        b = t["building"]
        if t.get("amenity") == "place_of_worship" or b in WORSHIP:
            return "worship"
        if b not in VAGUE:
            return b
        for key, values in SERVES.items():
            if t.get(key) in values:
                return values[t[key]]
        return ("hospital" if t.get("healthcare") else "retail" if t.get("shop") else "office" if t.get("office")
                else "industrial" if t.get("industrial") or t.get("craft") else None)

    def make(self, rec, t, kind, g, here):
        if kind is None or rec.get("bare"):
            return
        small = g.area < 300 and rec["h"] <= 12  # a cafe in a shophouse still looks like a shophouse
        around = self.own(t) is None and kind in ("office", "retail", "industrial")  # a guess from the land use: not for a house or a tower there
        if t["building"] in VAGUE and not (small and kind != "school") and not (around and (g.area < 400 or rec["h"] >= 35)):
            if not t["known"] and g.area > 300:
                rec["h"] = METRES.get(kind, rec["h"])
            rec["s"] = building_style({**t, "building": "civic" if kind in ("sports_hall", "museum", "stadium") else kind}, rec["h"])
        if kind == "stadium":
            covered = t.get("covered") == "yes" or re.search(r"indoor|arena|dome|hall", t.get("name", ""), re.I) or rec.get("r") in ("dome", "round")
            r = shapely.minimum_rotated_rectangle(g).exterior.coords
            wide = min(math.dist(r[0], r[1]), math.dist(r[1], r[2])) > 70  # room for a pitch inside
            rec["u"] = "hall" if covered else "stadium" if wide else "stand"
        elif kind == "grandstand":
            rec["u"] = "stand"
        elif kind in ("sports_hall", "sports_centre", "hangar", "riding_hall") and g.area > 250:
            rec["u"] = "hall"
        elif kind == "parking" and g.area > 400:
            rec["u"] = "carpark"
        if rec.get("u") == "stand":  # people on it look at the middle of the grounds
            c = next((x[0].centroid for x in here if x[1] == "sport"), None)
            if c:
                rec["to"] = [round(c.x, 1), round(c.y, 1)]


MADE = {"water_tower": "water_tower", "lighthouse": "lighthouse", "windmill": "windmill", "cooling_tower": "cooling_tower", "storage_tank": "tank", "silo": "tank",
        "gasometer": "tank"}


def made(t, g):
    """Towers and tanks that say themselves what they are."""
    area = g.area
    b = t.get("building")
    u = MADE.get(t.get("man_made")) or (MADE.get(b) if b in MADE else None)
    if u is None and t.get("tower:type") == "cooling":
        u = "cooling_tower"
    limit = {"water_tower": 900, "lighthouse": 400, "windmill": 400}.get(u, 9000)
    round_ = area > .55 * shapely.minimum_bounding_circle(g).area if u else False
    return u if round_ and 6 < area < limit else None
