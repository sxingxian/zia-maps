"""What a building is for, when its own tags do not say it.

Most buildings are mapped as `building=yes`. What they are for stands beside that (`amenity=place_of_worship`), on a point
inside, on the grounds around them (a school with ten buildings), or, for Singapore, in the government's land use plan.
"""
import json
import math
import os
import re
import unicodedata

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
                **dict.fromkeys(("hospital", "nursing_home"), "hospital"), "clinic": "clinic", "police": "police", "fire_station": "fire", "library": "library",
                **dict.fromkeys(("townhall", "courthouse"), "court"), "community_centre": "community", **dict.fromkeys(("marketplace", "food_court"), "market"),
                **dict.fromkeys(("theatre", "arts_centre", "social_facility", "public_building", "events_venue", "crematorium", "conference_centre"), "civic"),
                **dict.fromkeys(("restaurant", "cafe", "fast_food", "bank", "pub", "bar", "cinema", "pharmacy", "post_office"), "retail"),
                "parking": "parking", "bus_station": "transportation"},
    "leisure": {**dict.fromkeys(("sports_hall", "sports_centre", "ice_rink", "swimming_pool", "bowling_alley"), "sports_hall"), "stadium": "stadium"},
    "tourism": {"hotel": "hotel", "hostel": "hotel", "museum": "museum", "gallery": "museum"},
    "aeroway": {"hangar": "hangar", "terminal": "transportation"},
    "man_made": {"works": "industrial"},
}
# the kinds that have a shape of their own in public.py; what stands on their grounds, or holds a point of the kind, is one
PUBLIC = {"police", "fire", "library", "court", "community", "market", "hospital", "clinic", "school"}
AROUND = {**{("amenity", k): v for k, v in SERVES["amenity"].items() if v in PUBLIC},
          ("landuse", "industrial"): "industrial", ("landuse", "commercial"): "office", ("landuse", "retail"): "retail"}
# Singapore's Master Plan (URA)
PLAN = {"PLACE OF WORSHIP": "worship", "EDUCATIONAL INSTITUTION": "school", "HEALTH & MEDICAL CARE": "hospital", "CIVIC & COMMUNITY INSTITUTION": "civic",
        "HOTEL": "hotel", "BUSINESS 1": "industrial", "BUSINESS 2": "industrial", "COMMERCIAL": "office"}
METRES = {"school": 14, "hospital": 18, "clinic": 11, "police": 12, "fire": 9, "library": 13, "court": 14, "community": 13, "market": 8, "hotel": 20, "parking": 12, "sports_hall": 11, "hangar": 12}

SAYS = [("muslim", r"\b(masjid|mosque|surau|musholl?a|mus?alla|moschee|mosqu[ée]e|mezquita|cami|camii)\b"),
        ("sikh", r"\b(gurdwara|gurudwara|sikh)\b"), ("jewish", r"\b(synagog\w*|shul|beit knesset)\b"),
        ("christian", r"\b(church|chapel|cathedral|basilica|bethesda|bethel|gospel|methodist|presbyterian|baptist|lutheran|anglican|evangelical|adventist|assembly of god|christ|"
                      r"[ée]glise|chapelle|kirche|kapelle|iglesia|capilla|catedral|igreja|chiesa|kerk|gereja|ko[śs]ci[óo][łl])\b|教堂|教会|教會|礼拜堂|禮拜堂|교회|성당"),
        ("hindu", r"\b(sri|shri|shree|mandir|kovil|koil|devasthanam|amman|murugan|ganesh\w*|vinayag\w*|krishnan|shiva|sivan|pura)\b"),
        ("buddhist", r"\b(buddh\w*|wat|vihara|zen|dharma)\b|寺|佛|精舍|절$"),
        ("taoist", r"\b(tao\w*|temple|miao|keng|kong|bio|beo)\b|宫|宮|庙|廟|觀|壇|坛|殿|祠|堂")]
# names that leave no doubt, where nobody noted the use
CALLED = [("community", r"\bcommunity (club|cent(re|er))$"), ("police", r"^(?!.*\b(old|former)\b).*\bpolice (station|cent(re|er)|head\w+|division|cantonment complex)\b"),
          ("fire", r"^(?!.*\b(old|former)\b).*\bfire station$"), ("clinic", r"\bpolyclinic$"), ("library", r"\b(public|national|community|regional) library$"),
          ("civic", r"^(?!.*\b(old|former)\b).*(\b(supreme|high|state|district|county|crown|magistrates|family justice) courts?\b|\bparliament\b|\b(city|town) hall\b|^ministry of\b)"),
          ("market", r"\b(hawker|food) cent(re|er)$|\bmarket$|\bmarket (and|&) (food|hawker)")]
SURE = re.compile(r"\b(church|chapel|cathedral|masjid|mosque|surau|gurdwara|synagogue)\b(?! *(street|st|road|rd|lane|view|hill|square|school|gate|park|hall|court|house|walk|end|farm|cottage))", re.I)
ORTHODOX = re.compile(r"orthodox|greek_catholic|coptic|russian|serbian|georgian|armenian|ethiopian")


def faith(name):
    return next((f for f, words in SAYS if re.search(words, name, re.I)), None)


with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "letters.json")) as _f:
    LETTERS = set(json.load(_f))
SHORT = [(r"\bNEIGHBOU?RHOOD POLICE CENT(RE|ER)\b", "NPC"), (r"\bHEADQUATERS\b", "HEADQUARTERS"), (r"\bBRANCH\b", ""), (r"\s*[(\[].*?[)\]]", ""), (r"[\u2018\u2019`]", "'"), (r"[\u2013\u2014]", "-")]


def title(t):
    """The name as it can stand on a wall: in capitals, without accents. None for what our letters cannot write."""
    for key in ("name", "name:en"):
        s = unicodedata.normalize("NFKD", t.get(key, "").replace("\u00df", "ss").translate(str.maketrans("\u00f8\u00d8\u0142\u0141\u0111\u0110\u0131", "oOlLdDi")))
        s = "".join(c for c in s if not unicodedata.combining(c)).upper()
        for find, put in SHORT:
            s = re.sub(find, put, s)
        s = " ".join(s.split())
        if 2 < len(s) <= 44 and not re.match(r"(BLK|BLOCK) ?\w{1,4}$", s) and set(s) <= LETTERS and re.search("[A-Z]{2}", s):
            return s
    return None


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
        self.spots, self.grounds, self.pumps, self.places = [], [], [], []

    # police posts and clinics often have a room in a block of flats, which a point there does not turn into a station
    POINTS = {"police", "fire_station", "community_centre", "library", "townhall", "courthouse", "hospital", "marketplace"}

    @classmethod
    def wants(cls, t):
        return t.get("amenity") in ("place_of_worship", "fuel") or t.get("amenity") in cls.POINTS and not re.search(r"\bpost\b", t.get("name", ""), re.I)

    def node(self, t, x, y):
        if t.get("amenity") == "place_of_worship":
            self.spots.append((shapely.Point(x, y), t.get("religion"), t.get("denomination", "")))
        elif t.get("amenity") == "fuel":
            self.pumps.append(shapely.Point(x, y))
        elif self.wants(t):
            self.places.append((shapely.Point(x, y), SERVES["amenity"][t.get("amenity")], title(t)))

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
        self.grounds.append((g, kind, t.get("religion") or faith(t.get("name", "")), t.get("denomination", ""), title(t)))

    def note(self, t, rec):
        """Keep with a building what is needed to settle it."""
        b = t.get("building")
        if b in OPEN:
            rec["_"] = {"fuel": t.get("amenity") == "fuel"}
        elif b in PLAIN or b in WORSHIP or b in ("stadium", "grandstand", "sports_hall", "sports_centre", "hangar", "riding_hall", "parking", "school", "hospital", "retail", "office"):
            keys = ("building", "name", "name:en", "amenity", "leisure", "tourism", "shop", "office", "craft", "healthcare", "aeroway", "man_made", "industrial", "religion",
                    "denomination", "building:levels", "covered", "sport", "operator", "owner", "residential")
            rec["_"] = {k: t.get(k) for k in keys if t.get(k)} | {"known": parse_height(t) is not None, "tall": (parse_metres(t.get("height")) or 0) >= 3}
        return rec

    def settle(self, buildings, plan=()):
        """Give the buildings [(record, shape)] their use: `u` for the ones with a shape of their own, and a fitting look and height."""
        self.fuel(buildings)
        grounds = self.grounds + [(g, PLAN[k], None, "", None) for g, k in plan if k in PLAN]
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
        inside = {}
        if self.places and len(buildings):
            for k, i in zip(*shapely.STRtree([g for _, g in buildings]).query([q for q, _, _ in self.places], predicate="within")):
                inside.setdefault(int(i), []).append(self.places[int(k)])
        holy, wait, signs = {}, {}, {}
        for i, (rec, g) in enumerate(buildings):
            t = rec.get("_")
            if t is None:
                continue
            own = self.own(t)
            here = [grounds[k] for k in on.get(i, ())]
            put = inside.get(i, ())
            if len({k for _, k, _ in put}) == 1 and own in (None, "public", "civic") and 200 < g.area < 6000 and self.storeys(t) <= 6 and not t.get("shop") \
                    and (not t.get("name") or title(t) in [name for *_, name in put]):  # a named building with a library in it is more than that
                own = put[0][1]
                rec["t"] = put[0][2]
            head = next((name for _, k, name in put if k == "police" and re.search(r"\bHEAD\w+|\bHQ\b", name or "")), None)
            if head and own in (None, "public", "civic", "office", "commercial"):
                own, t = "police", {**t, "name": head}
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
                    of = min(near, key=lambda x: x[0].area) if near and g.area > 60 else None
                    own = of and of[1]
                    if own in PUBLIC:
                        signs.setdefault(id(of), (of, []))[1].append(i)
            self.make(rec, t, own, g, here)
        for of, them in signs.values():  # the largest building of a school has its name
            c = of[0].centroid
            for i in them:
                buildings[i][0]["at"] = [round(c.x), round(c.y)]
            i = max(them, key=lambda i: buildings[i][1].area)
            if of[4] and buildings[i][0].get("u") and "t" not in buildings[i][0]:
                buildings[i][0]["t"] = of[4]
            for k in them:  # and the shed beside a police station is a shed
                if k != i and of[1] not in ("school", "hospital"):
                    buildings[k][0].pop("u", None)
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
            if not rec.get("t") or rec.get("u") not in PUBLIC | {"named"}:
                rec.pop("t", None)
            if rec.get("u") != "school":
                rec.pop("at", None)

    @staticmethod
    def face(buildings, roads):
        """Turn the public ones to the nearest street: `way`, from the building to it."""
        some = [(rec, g) for rec, g in buildings if rec.get("u") in PUBLIC | {"named"}]
        if not some or not roads:
            return
        tree = shapely.STRtree(roads)
        for rec, g in some:
            k = tree.query_nearest(g, max_distance=120)
            if len(k):
                (x0, y0), (x1, y1) = shapely.shortest_line(g, roads[k[0]]).coords[:]
                far = math.hypot(x1 - x0, y1 - y0)
                if far > .5:
                    rec["way"] = [round((x1 - x0) / far, 2), round((y1 - y0) / far, 2)]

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
        use = SERVES["amenity"].get(t.get("amenity"))
        if use in PUBLIC and b not in ("residential", "house", "construction"):
            return use  # an office building that is a police station
        if b in ("yes", "building", "public", "civic", "commercial", "retail"):
            use = next((k for k, words in CALLED if re.search(words, t.get("name", ""), re.I)), None)
            if use:
                return use
        if b not in VAGUE:
            return b
        for key, values in SERVES.items():
            if t.get(key) in values:
                return values[t[key]]
        return ("clinic" if t.get("healthcare") else "retail" if t.get("shop") else "office" if t.get("office")
                else "industrial" if t.get("industrial") or t.get("craft") else None)

    def make(self, rec, t, kind, g, here):
        if kind == "market" and rec.get("bare") == "open" and g.area > 250:
            rec["u"] = "market"
        if kind is None or rec.get("bare"):
            return
        small = g.area < (160 if kind in PUBLIC else 300) and rec["h"] <= 12  # a cafe in a shophouse still looks like a shophouse
        around = self.own(t) is None and kind in ("office", "retail", "industrial")  # a guess from the land use: not for a house or a tower there
        if kind in PUBLIC and t["building"] in ("public", "civic", "commercial") and not small:
            rec["s"] = "civic"
            if not t["known"]:
                rec["h"] = METRES[kind]
        if t["building"] in VAGUE and not (small and kind != "school") and not (around and (g.area < 400 or rec["h"] >= 35)):
            if not t["known"] and g.area > 300:
                rec["h"] = METRES.get(kind, rec["h"])
            rec["s"] = building_style({**t, "building": "civic" if kind in PUBLIC | {"sports_hall", "museum", "stadium"} else kind}, rec["h"])
        n = self.storeys(t)
        if kind in PUBLIC and g.area > (320 if kind == "market" else 140) and not small and not (kind == "market" and n > 2):
            high = rec["h"] > (60 if kind in ("police", "hospital") else 40)
            rec["u"] = "named" if high or kind == "community" and n > 9 else kind
            rec["n"] = n
        elif kind in ("civic", "public", "museum", "university", "college") and t.get("name") and g.area > 500 and self.own(t) is not None:
            rec["u"] = "named"
        if rec.get("u") in PUBLIC | {"named"} and t.get("name"):
            rec["t"] = title(t)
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
