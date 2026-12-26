"""Names of places in an OSM extract, for finding one on the phone.

names(pbf, box) -> {cell: [[name, kind, where, lon, lat, other name], ...]}

A cell is a quarter degree, named by Valhalla's number for its small tile, so that roads and names of a spot go
together. lon and lat are in 1/100000 degree. `where` is the street or address, for telling two of the same name apart.
kind: a = area or town, s = street, b = address or building, t = train or bus station, p = any other place
n = a street with a Chinese name and its house numbers, as Taiwan has every house on the map, millions of them: one row
for each street of a district, [name, "n", district, lon, lat, English name, "200,12,-5;204,40,-6"], each number with how
far it is from lon and lat. Of the houses on one side only one in about 25 m is there; the phone takes the closest.
"""
import math
import re

import osmium
from osmium.filter import KeyFilter

PLACES = ("amenity", "shop", "tourism", "leisure", "office", "healthcare", "historic", "craft", "aeroway", "natural")
SKIP = {"parking_space", "bench", "waste_basket", "vending_machine", "parking_entrance", "tree", "information", "bicycle_parking", "atm"}
TOWNS = {"city", "town", "village", "suburb", "neighbourhood", "quarter", "hamlet", "island", "borough"}
STATIONS = {"station", "halt", "subway_entrance"}
FAR = 0.01  # degrees, about 1 km: streets of one name further apart than this are two streets
MOST = 80  # letters
APART = 0.00025  # degrees, about 25 m


def cell(lon, lat):
    return math.floor((lat + 90) * 4) * 1440 + math.floor((lon + 180) * 4)


def kind(t):
    if t.get("railway") in STATIONS or t.get("amenity") in ("bus_station", "ferry_terminal"):
        return "t"
    if t.get("place") in TOWNS:
        return "a"
    if any(k in t and t[k] not in SKIP and t[k] != "no" for k in PLACES):
        return "p"
    if "building" in t:
        return "b"
    return None


def only_chinese(s):
    """No name that someone who reads only Latin letters can use (Chinese, Japanese, Korean)"""
    return bool(re.search(r"[\u3040-\u30ff\u3400-\u9fff\uac00-\ud7af]", s)) and not re.search(r"[A-Za-z]{2}", s)


def street_and_number(t):
    return t.get("addr:street") or t.get("addr:place") or "", t.get("addr:housenumber") or ""


def house(t):
    """(忠孝東路四段, 200) of 忠孝東路四段200之1號, and (中正路100巷, 5) whichever of the two tags holds the lane"""
    street, number = street_and_number(t)
    m = only_chinese(street) and re.fullmatch(r"(.*?\D)(\d{1,5})(?:[-之附建~、;,.]\s?\d+)*(?:號.*)?", street + number)
    return (m[1].removesuffix("臨"), int(m[2])) if m and number else None


def address(t):
    street, number = street_and_number(t)
    if only_chinese(street) and number:  # 忠孝東路四段200號
        return street + number + ("號" if number[-1].isdigit() else "")
    return f"{number} {street}".strip() if street else ""


def rows_of(t):
    """What one thing on the map is found by: [name, kind, where, other name]"""
    where, code = address(t), t.get("addr:postcode", "")
    other = t.get("name:en") or t.get("alt_name") or ""
    name, k = t.get("name"), kind(t)
    if name and k:
        yield [name, k, " ".join(x for x in (where, code) if x), other if other != name else ""]
    elif where and t.get("addr:housenumber"):
        yield [where, "b", code, ""]


def middle(o):
    if o.is_node():
        return (o.location.lon, o.location.lat) if o.location.valid() else None
    at = [(n.lon, n.lat) for n in o.nodes if n.location.valid()] if o.is_way() else \
         [(n.lon, n.lat) for r in o.outer_rings() for n in r]
    if not at:
        return None
    xs, ys = zip(*at)
    return (min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2


def thinned(houses):
    """One in about 25 m of the houses of each side, and always the first and the last."""
    kept = []
    for side in (0, 1):
        its = sorted(h for h in set(houses) if h[0] % 2 == side)
        for i, h in enumerate(its):
            if i in (0, len(its) - 1) or math.hypot(h[1] - last[1], h[2] - last[2]) > APART:
                kept.append(h)
                last = h
    return sorted(kept)


def names(pbf, box):
    w, s, e, n = box
    out, seen, streets, houses, english = {}, set(), {}, {}, {}

    def add(row, lon, lat):
        if not (w <= lon < e and s <= lat < n):
            return
        name, k, where, other = (" ".join(x.split())[:MOST] for x in row)
        key = (name.lower(), k, where.lower(), round(lon, 3), round(lat, 3))
        if not name or key in seen:
            return
        seen.add(key)
        out.setdefault(cell(lon, lat), []).append([name, k, where, round(lon * 1e5), round(lat * 1e5), *([other] if other else [])])

    keys = KeyFilter("name", "addr:housenumber")
    for o in osmium.FileProcessor(pbf).with_locations().with_areas(keys).with_filter(keys):
        t = dict(o.tags)
        if o.is_way() and "highway" in t:
            at = middle(o)
            if at and "name" in t:
                english.setdefault(t["name"], t.get("name:en", ""))
                near = streets.setdefault(t["name"], [])
                if not any(abs(at[0] - x) < FAR and abs(at[1] - y) < FAR for x, y in near):
                    near.append(at)
                    add([t["name"], "s", "", t.get("name:en", "") if t.get("name:en") != t["name"] else ""], *at)
            continue
        if o.is_relation() or (o.is_way() and o.is_closed()):
            continue  # comes again as an area
        at = middle(o)
        if at and (h := house(t)) and not (t.get("name") and kind(t)):
            parts = [*dict.fromkeys(t[k] for k in ("addr:city", "addr:district", "addr:town", "addr:suburb") if t.get(k))]
            district = ("" if all(map(only_chinese, parts)) else " ").join(parts)  # 臺北市大安區, but 香港 Hong Kong 中西區
            if w <= at[0] < e and s <= at[1] < n:
                # without a district: a street of that name in another town is another street
                houses.setdefault((h[0], district or (round(at[0] * 20), round(at[1] * 20))), []).append((h[1], *at))
        elif at:
            for row in rows_of(t):
                add(row, *at)
    for (street, district), its in houses.items():
        lon, lat = (sorted(h[i] for h in its)[len(its) // 2] for i in (1, 2))
        x, y = round(lon * 1e5), round(lat * 1e5)
        out.setdefault(cell(lon, lat), []).append([street, "n", district[:MOST] if isinstance(district, str) else "", x, y, english.get(street, ""),
            ";".join(f"{number},{round(a * 1e5) - x},{round(b * 1e5) - y}" for number, a, b in thinned(its))])
    for rows in out.values():
        rows.sort(key=lambda r: (r[0], r[3], r[4]))
    return out
