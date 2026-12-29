"""The MTR stations as they are built: every floor, stair, escalator, lift, gate and platform at its place, from the Lands
Department's 3D Indoor Map of MTR stations (free also for paid apps once it is named: "Map from Lands Department, CSDI Portal").

    fetch: python3 bus/halls_hongkong.py fetch DIR      one request for each station and kind, slowly
    write: python3 bus/halls_hongkong.py write DIR OUT  lengths in decimetres; x along the platforms, z across, y up
"""
import collections, json, math, os, re, sys, time, urllib.parse, urllib.request
from shapely import affinity, force_2d, set_precision
from shapely.geometry import LineString, MultiPolygon, Point, Polygon, box, shape
from shapely.ops import linemerge, unary_union

API = 'https://mapapi.hkmapservice.gov.hk/ogc/wfs/indoor/mtr_'
KINDS = ('level_polygon', 'unit_polygon', 'opening_line', 'amenity_point', 'occupant_point')
LINES = {'Tsuen Wan': 'TWL', 'Island': 'ISL', 'Kwun Tong': 'KTL', 'South Island': 'SIL', 'East Rail': 'EAL', 'Tuen Ma': 'TML',
         'Tseung Kwan O': 'TKL', 'Tung Chung': 'TCL', 'Disneyland Resort': 'DRL', 'Airport Express': 'AEL'}
ENDS = {'Lo Wu': 'EAL', 'City': 'AEL', 'AsiaWorld-Expo': 'AEL', 'Airport': 'AEL', 'Tiu Keng Leng': 'KTL', 'Whampoa': 'KTL', 'Tuen Mun': 'TML', 'Wu Kai Sha': 'TML'}  # where the map leaves out the line
SHOP = {'restaurant': 'Food', 'bank': 'Bank', 'conveniencestore': 'Shop', 'shopping': 'Shop', 'fashionaccessories': 'Shop', 'healthcare': 'Health'}
OPEN = ('walkway', 'lobby', 'platform', 'steps', 'ramp', 'movingwalkway', 'unspecified', 'stairs', 'escalator', 'elevator', 'unenclosedarea')


def ask(kind, venue=None):
    q = dict(service='WFS', version='1.1.0', request='GetFeature', outputFormat='application/json')
    if venue:
        q['cql_filter'] = f"venue_id='{venue}'"
    for n in range(5):
        try:
            req = urllib.request.Request(API + kind + '?' + urllib.parse.urlencode(q), headers={'User-Agent': 'station-plans/1.0'})
            return urllib.request.urlopen(req, timeout=60).read()
        except OSError:
            time.sleep(15 * (n + 1))
    raise SystemExit(f'{kind}: no answer')


def fetch(to):
    os.makedirs(to, exist_ok=True)
    venues = ask('venue_polygon')
    open(f'{to}/venues.json', 'wb').write(venues)
    for f in json.loads(venues)['features']:
        v = f['properties']['venue_id']
        for k in KINDS:
            if not os.path.exists(f'{to}/{v}_{k}.json'):
                open(f'{to}/{v}_{k}.json', 'wb').write(ask(k, v))
                time.sleep(1.2)


def parts(g, kind='Polygon'):
    return [] if g.is_empty else [q for p in getattr(g, 'geoms', [g]) for q in ([p] if p.geom_type == kind else parts(p, kind) if hasattr(p, 'geoms') else [])]


def joined(lines):
    g = unary_union(lines)
    return parts(linemerge(g) if g.geom_type == 'MultiLineString' else g, 'LineString')


def line_of(words):
    return next((LINES[q] for q in sorted(LINES, key=len, reverse=True) if q.lower() in (words or '').lower()), '')


def straight(s):  # its pieces between the corners; a ring starts at one
    cs, out = list(s.simplify(.05).coords), []
    bend = lambda a, b, c: abs((math.atan2(c[1] - b[1], c[0] - b[0]) - math.atan2(b[1] - a[1], b[0] - a[0]) + math.pi) % (2 * math.pi) - math.pi) > .7
    if cs[0] == cs[-1]:
        n = next((i for i in range(1, len(cs) - 1) if bend(*cs[i - 1:i + 2])), 0)
        cs = cs[n:-1] + cs[:n + 1]
    for p in cs:
        if out and len(out[-1]) > 1 and bend(*out[-1][-2:], p):
            out.append([out[-1][-1]])
        out[-1].append(p) if out else out.append([p])
    return [LineString(q) for q in out]


def rect(g):  # its longer axis: from one end to the other, and how wide
    r = list(g.minimum_rotated_rectangle.exterior.coords)
    if math.dist(r[0], r[1]) < math.dist(r[1], r[2]):
        r = r[1:] + r[1:2]
    mid = lambda a, b: ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2)
    return mid(r[1], r[2]), mid(r[3], r[0]), math.dist(r[1], r[2])


def station(name, feats, notes):
    """feats: kind -> features. Returns what the app draws."""
    lon, lat = (feats['bbox'][0] + feats['bbox'][2]) / 2, (feats['bbox'][1] + feats['bbox'][3]) / 2
    kx, ky = 111320 * math.cos(math.radians(lat)), 110574
    here = lambda g: affinity.affine_transform(force_2d(shape(g)), [kx, 0, 0, -ky, -lon * kx, lat * ky])
    P = lambda f: f['properties']
    levels = {P(l)['level_id']: dict(id=P(l)['level_id'], z=P(l)['level_z_value'], no=P(l)['level_short_name_en'] or '', name=P(l)['level_name_en'] or '', poly=here(l['geometry']).buffer(0), units=[]) for l in feats['level_polygon']}
    for u in feats['unit_polygon']:
        if P(u)['level_id'] in levels:
            g = here(u['geometry']).buffer(0)
            if not g.is_empty:
                levels[P(u)['level_id']]['units'].append(dict(kind=P(u)['unit_category'], g=g, paid=P(u)['section_category'] == 'paidarea', track='track' in (P(u)['unit_name_en'] or '').lower(), id=P(u)['unit_id'], lev=P(u)['level_id']))
    pts = [dict(kind=P(a)['amenity_category'], name=' '.join((P(a)['amenity_name_en'] or '').replace(' ti ', ' to ').split()), p=here(a['geometry']), lev=P(a)['level_id'], unit=P(a)['unit_id']) for a in feats['amenity_point']]
    for a in pts:  # some platforms are drawn as a room
        for u in levels[a['lev']]['units'] if a['kind'] == 'platform' and a['lev'] in levels else []:
            if u['kind'] == 'room' and u['g'].area > 200 and u['g'].buffer(1).contains(a['p']):
                u['kind'] = 'platform'
    # platforms, and the beds the tracks lie in
    edges = []
    for k, l in levels.items():
        plat = unary_union([u['g'] for u in l['units'] if u['kind'] == 'platform'])
        l['beds'] = [u['g'] for u in l['units'] if u['track'] or u['kind'] == 'unspecified' and not plat.is_empty and u['g'].area > 120 and u['g'].buffer(.6).intersection(plat.boundary).length > 25]
        l['bed'] = unary_union(l['beds'])
        if plat.is_empty and l['beds'] and any(a['lev'] == k and a['kind'] == 'platform' for a in pts): # not drawn by itself: what lies beside the track
            plat = l['poly'].difference(l['bed'])
        named = [(m, a) for a in pts if a['lev'] == k and a['kind'] == 'platform' for m in [re.match(r'(?i)(?:arrival |departure )?platform ?(\d(?:[a-z]\b)?)?(?: ?(?:to )?((?:(?! to ).)*?) (?:Line|Express))?(?: ?(?:to|end|(from)) (?:or from )?(.*))?$', a['name'])] if m]
        if any(m[1] or m[4] for m, _ in named):
            named = [q for q in named if q[0][1] or q[0][4]]
        named = [q for q in named if q[0][4] or not any(o[0][4] and o[0][1] == q[0][1] for o in named)]  # one platform named twice
        for i, (m, a) in enumerate(named):
            a['no'] = (m[1] or '', line_of(m[2] or (m[4] if 'of ' in (m[4] or '') else '')) or ENDS.get((m[4] or '').split('/')[0].strip(), ''), 'Hong Kong' if m[3] else m[4] or '', i)
        near = joined(parts(plat.boundary.intersection(l['bed'].buffer(.7)), 'LineString')) if l['beds'] and not plat.is_empty else []
        near = [p for q in near for p in straight(q) if p.length > 6]
        if named and l['beds'] and sum(p.length for p in near) < 60:  # an edge with many corners: that of the track instead
            near = [p for q in joined(parts(l['bed'].simplify(1).boundary.intersection(plat.buffer(2)), 'LineString')) for p in straight(q) if p.length > 6]
        by = collections.defaultdict(list)
        for s in near:
            if named:
                m, a = min(named, key=lambda q: q[1]['p'].distance(s))
                by[a['no']].append((s, m))
        for no, its in by.items():
            edges.append(dict(no=no[0], line=no[1], to=re.sub(r'(?i)^of .*| \d$', '', no[2]), lev=k, its=[s for s, _ in its]))
        if named and not by:
            notes.append(f'{name}: no edge for {[a["name"] for _, a in named]}')
    if not edges:
        notes.append(f'{name}: no platforms')
        return None
    # x runs the way most of the platforms do
    ways = collections.Counter()
    for e in edges:
        for q in e['its']:
            (ax, ay), (bx, by) = q.coords[0], q.coords[-1]
            ways[round(math.degrees(math.atan2(by - ay, bx - ax)) / 2) * 2 % 180] += q.length
    way = math.radians(max(ways, key=lambda d: sum(n * max(0, 1 - abs((d - o + 90) % 180 - 90) / 6) for o, n in ways.items())))
    near = [(math.atan2(q.coords[-1][1] - q.coords[0][1], q.coords[-1][0] - q.coords[0][0]) - way + math.pi / 2) % math.pi - math.pi / 2 for e in edges for q in e['its'] if q.length > 40]
    way += min(near, key=abs, default=0)
    way = (way + math.pi / 2) % math.pi - math.pi / 2
    box_ = unary_union([s for e in edges for s in e['its']])
    turn = lambda g: affinity.rotate(g, -way, origin=(0, 0), use_radians=True)
    c = turn(box_).bounds
    mx, my = (c[0] + c[2]) / 2, (c[1] + c[3]) / 2
    move = lambda g: affinity.translate(turn(g), -mx, -my)
    for l in levels.values():
        l['poly'], l['bed'] = move(l['poly']), move(l['bed'])
        l['beds'] = [move(q) for q in l['beds']]
        for u in l['units']:
            u['g'] = move(u['g'])
        l['doors'] = [move(here(o['geometry'])) for o in feats['opening_line'] if P(o)['level_id'] == l['id'] and P(o)['opening_category'] == 'pedestrian.principal']
    for p in pts:
        p['p'] = move(p['p'])
    # of the tunnels only what lies beside the platforms; what stands inside a floor is a block, not a pit
    for k, l in levels.items():
        near = unary_union([move(s) for e in edges if e['lev'] == k for s in e['its']]).buffer(15)
        away = l['bed'].difference(near)
        l['cut'] = away.buffer(.4)
        l['poly'], l['bed'], l['beds'] = l['poly'].difference(away.buffer(.02)), l['bed'].intersection(near), [q.intersection(near) for q in l['beds']]
    # one floor for all levels of the same name
    floors = collections.defaultdict(list)
    for k, l in levels.items():
        rail = {e['lev'] for e in edges}
        twin = next((q for q in floors[l['no'], None] if abs(levels[q]['z'] - l['z']) > 1), None)
        floors[l['no'], k if k in rail and twin else None].append(k)  # two lines, one above the other, can have the same letter
    floors = {n: ks for n, ks in floors.items() if ks}
    order = sorted(floors.values(), key=lambda ks: -max(levels[k]['z'] for k in ks if levels[k]['poly'].area == max(levels[q]['poly'].area for q in ks)))
    floor_of = {k: n for n, ks in enumerate(order) for k in ks}
    base = [next(levels[k]['z'] for k in ks if levels[k]['poly'].area == max(levels[q]['poly'].area for q in ks)) for ks in order]
    # ways up and down: each level shows its part of them
    moving = [dict(u, z=levels[u['lev']]['z'], ends=rect(u['g'])) for l in levels.values() for u in l['units'] if u['kind'] in ('escalator', 'stairs')]
    runs, wells, used, cores = [], collections.defaultdict(list), set(), []
    def lined(o, e):
        (a, b, w), (c, d, v) = o['ends'], e['ends']
        l = math.dist(a, b) or 1
        ux, uy = (b[0] - a[0]) / l, (b[1] - a[1]) / l
        m, n = math.dist(c, d) or 1, ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2)
        t = ((c[0] + d[0]) / 2 - n[0], (c[1] + d[1]) / 2 - n[1])
        al, ac = t[0] * ux + t[1] * uy, abs(-t[0] * uy + t[1] * ux)
        return abs((d[0] - c[0]) * uy - (d[1] - c[1]) * ux) / m < .12 and ac < .9 and abs(w - v) < 1.2, al, l, m, (ux, uy), n
    pairs = []
    for o in moving:
        for e in moving:
            if o['kind'] == e['kind'] and 1.5 < o['z'] - e['z'] < 30:
                ok, al, l, m, u, n = lined(o, e)
                if ok and abs(al) < (l + m) / 2 + 2.5:
                    pairs.append((o['z'] - e['z'], abs(abs(al) - (l + m) / 2), o, e, al, l, m, u, n))
    size = lambda u: math.dist(*u['ends'][:2])
    for u in moving:
        if u['kind'] == 'stairs' and (size(u) < u['ends'][2] * 1.7 or size(u) < 3):
            cores.append(u); used.add(u['id'])
    for drop, _, o, e, al, l, m, u, n in sorted(pairs, key=lambda p: p[:2]):
        if ('d', o['id']) in used or ('u', e['id']) in used or o['id'] in used or e['id'] in used:
            continue
        s = 1 if al >= 0 else -1
        lo, hi = min(-l / 2, al - m / 2), max(l / 2, al + m / 2)
        if hi - lo < drop * 1.1:
            continue
        used |= {('d', o['id']), ('u', e['id'])}
        top, foot = (lo, hi) if s > 0 else (hi, lo)
        at = lambda d: (n[0] + d * u[0], n[1] + d * u[1])
        runs.append((o['kind'], min(o['ends'][2], e['ends'][2]), at(top), o['lev'], at(foot), e['lev']))
        wells[o['lev']].append(o['g'])
    taken = {q[1] for q in used if isinstance(q, tuple)}
    for u in moving: # its other part is not drawn: which way it goes is told by what lies at its ends
        if u['id'] in used or u['id'] in taken:
            continue
        a, b, w = u['ends']
        l = levels[u['lev']]
        ground = unary_union([q['g'] for q in l['units'] if q['kind'] in ('walkway', 'lobby', 'platform', 'unspecified')])
        if ground.is_empty:
            ground = l['poly'].difference(u['g'])
        if Point(a).distance(ground) > Point(b).distance(ground):
            a, b = b, a # a: the end on this level
        best = None
        for k, o in levels.items():
            d = o['z'] - l['z']
            if abs(d) > 1.5 and abs(d) < 25:
                far = o['poly'].distance(Point(b))
                if far < 6 and (best is None or (round(far / 3), abs(d)) < best[0]):
                    best = ((round(far / 3), abs(d)), k, d)
        if not best:
            if math.dist(a, b) > 2:  # between two parts of one floor, whose heights nobody tells: it is drawn flat
                runs.append((u['kind'], w, a, u['lev'], b, u['lev']))
            continue
        long = abs(best[2]) * (1.732 if u['kind'] == 'escalator' else 1.7) + 3
        dx, dy = (b[0] - a[0]) / (math.dist(a, b) or 1), (b[1] - a[1]) / (math.dist(a, b) or 1)
        if best[2] > 0:
            top = (a[0] + dx * long, a[1] + dy * long)
            runs.append((u['kind'], w, top, best[1], a, u['lev'])); wells[best[1]].append(LineString([(a[0] + dx * 3, a[1] + dy * 3), (top[0] - dx * 1, top[1] - dy)]).buffer(w / 2 + .1, cap_style=2))
        else:
            runs.append((u['kind'], w, a, u['lev'], (a[0] + dx * long, a[1] + dy * long), best[1])); wells[u['lev']].append(u['g'])
    d1 = lambda v: round(v * 10)
    line = lambda cs: [v for p in cs for v in (d1(p[0]), d1(p[1]))]
    def rings(g, least=2):
        return [[line(q.exterior.coords[:-1])] + [line(h.coords[:-1]) for h in q.interiors if Polygon(h).area > .8] for q in parts(set_precision(g.simplify(.15).buffer(-.08, join_style=2), .1)) if q.area > least]  # a hair smaller, so that no hole touches the outline
    ground = next((n for n, ks in enumerate(order) if levels[ks[0]]['no'] == 'G'), None)
    out = []
    for n, ks in enumerate(order):
        f = dict(no=levels[ks[0]]['no'], y=d1(base[n]), parts=[])
        for k in ks:
            l = levels[k]
            solid = [u for u in l['units'] if u['kind'] not in OPEN]
            lifts = [u for u in l['units'] if u['kind'] == 'elevator']
            shut = unary_union([u['g'] for u in solid])
            floor = l['poly'].difference(l['bed']).difference(shut)
            hole = unary_union([w.buffer(-.05, join_style=2) for w in wells[k]]) if wells[k] else Polygon()
            ways = [LineString([a, b]).buffer(w / 2 + .1, cap_style=2) for _, w, a, i, b, j in runs if k in (i, j)]
            doors = [q['p'].buffer(3) for q in pts if q['lev'] == k and q['kind'] == 'entry'] + [q.buffer(.5) for q in l['doors']]
            gone = unary_union([*ways, *doors, l['cut']])
            solid_wall = []
            for g in parts(l['poly'].simplify(.15)):
                for h in [g.exterior, *g.interiors]:
                    if h is g.exterior or Polygon(h).area > 900 or Polygon(h).intersects(unary_union(ways + wells[k])):
                        solid_wall += parts(LineString(h.coords).difference(gone), 'LineString')
                    elif Polygon(h).area > .8:
                        cores.append(dict(lev=k, g=Polygon(h)))
            walls = []
            for s in solid_wall:
                for a, b in zip(s.coords, s.coords[1:]):
                    q = math.dist(a, b)
                    if q < .3:
                        continue
                    if l['poly'].contains(Point((a[0] + b[0]) / 2 + (b[1] - a[1]) / q * .2, (a[1] + b[1]) / 2 - (b[0] - a[0]) / q * .2)): # what is inside lies to the other side
                        a, b = b, a
                    walls += line([a, b])
            p = dict(y=d1(l['z'] - base[n]), floor=rings(floor.difference(hole)), walls=walls, wells=[line(q.exterior.coords[:-1]) for w in wells[k] for q in parts(w.simplify(.1))])
            if l['beds']:
                p['beds'] = [r for q in l['beds'] for r in rings(q)]
            what = {q['unit']: q for q in pts if q['lev'] == k}
            sells = [(here_, c) for here_, c in feats['shops'].get(k, [])]
            rooms = []
            for u in solid:
                word = 'Toilets' if u['kind'].startswith('restroom') else 'Baby care' if u['kind'] == 'mothersroom' else ''
                if not word:
                    word = next((w for q, w in sells if u['g'].buffer(.5).contains(move(q))), '')
                if not word:
                    word = 'Customer service' if any(q['kind'] == 'information' and u['g'].buffer(.8).contains(q['p']) and 'octopus' not in q['name'].lower() for q in pts if q['lev'] == k) else ''
                rooms += [[word, line(q.exterior.coords[:-1])] for q in parts(u['g'].simplify(.15)) if q.area > 1 and (word or q.area < 1200)]  # more is a mall or a depot beside it
            if rooms:
                p['rooms'] = rooms
            if lifts:
                p['lifts'] = [[d1(a) for a in (q.centroid.x, q.centroid.y)] + [d1(math.dist(*rect(q)[:2])), d1(rect(q)[2]), round(math.degrees(math.atan2(rect(q)[1][1] - rect(q)[0][1], rect(q)[1][0] - rect(q)[0][0])))] for u in lifts for q in [u['g']]]
            # the line between the paid area and the rest: gates where the map has them, glass elsewhere
            paid = unary_union([u['g'].buffer(.12) for u in l['units'] if u['paid']]); free = unary_union([u['g'].buffer(.12) for u in l['units'] if not u['paid'] and u['kind'] in OPEN])
            gate = [q for q in pts if q['lev'] == k and q['kind'] == 'faregate']
            if gate and not paid.is_empty and not free.is_empty:
                rail = [s.simplify(.2) for s in joined(parts(paid.boundary.intersection(free), 'LineString')) if s.length > 1]
                rows = []
                for s in rail:
                    cs = list(s.coords)
                    for a, b in zip(cs, cs[1:]):
                        g = LineString([a, b])
                        if g.length < .4:
                            continue
                        hit = [q for q in gate if min(rail, key=lambda r: r.distance(q['p'])) is s and q['p'].distance(g) < 4 and q['p'].distance(g) < s.distance(q['p']) + .05]
                        rows.append(([1 if q['name'].lower().startswith('entry') else 2 for q in hit], line([a, b])))
                p['rail'] = [[1 if h else 0, *r] for h, r in rows]
                if not any(h for h, _ in rows):
                    notes.append(f'{name}: gates on {l["no"]} away from the line')
            exits = [(m[1], q['p']) for q in pts if q['lev'] == k and q['kind'] == 'entry' for m in [re.match(r'(?i)exit (\w{1,3})$', q['name'])] if m]
            if exits:
                p['exits'] = [[i, d1(q.x), d1(q.y)] for i, q in exits]
            f['parts'].append(p)
        if n == ground:
            f['street'] = rings(unary_union([levels[k]['poly'].buffer(7, join_style=2, mitre_limit=2) for k in ks]).difference(unary_union([w for k in ks for w in wells[k]] or [Polygon()])))
        f['title'] = max((levels[k] for k in ks), key=lambda l: l['poly'].area)['name']
        rows = []
        for e in sorted((e for e in edges if floor_of[e['lev']] == n), key=lambda e: e['no']):
            its = [move(s) for s in e['its']]
            (ax, ay), (bx, by) = max(its, key=lambda s: s.length).coords[0], max(its, key=lambda s: s.length).coords[-1]
            if bx < ax:
                ax, ay, bx, by = bx, by, ax, ay
            along = lambda p: (p[0] * (bx - ax) + p[1] * (by - ay)) / math.dist((ax, ay), (bx, by))
            its.sort(key=lambda s: min(map(along, s.coords)))
            cs = []
            for s in its:
                q = list(s.coords)
                q = q if along(q[0]) <= along(q[-1]) else q[::-1]
                cs += [p for p in q if not cs or along(p) > along(cs[-1]) + .3]
            if len(cs) < 2:
                notes.append(f'{name}: platform {e["no"]} too short'); continue
            s = LineString(cs).simplify(.25)
            bed = levels[e['lev']]['bed']
            side = max((1, -1), key=lambda d: bed.intersection(s.parallel_offset(1.6 * d, 'left')).length) # left of it as z runs: towards -z
            t = s.parallel_offset(1.6 * side, 'left')
            t = list(t.coords)
            t = t if along(t[0]) < along(t[-1]) else t[::-1]
            code = e['line'] or next((o['line'] for o in edges if o['line'] and o['lev'] == e['lev']), '') or next((o['line'] for o in edges if o['line']), '') or 'AEL'
            rows.append([e['no'], code, [{'Tuen Ma': 'Tuen Mun', 'Tuen Mum': 'Tuen Mun', 'Tsuen wan': 'Tsuen Wan'}.get(q.strip(), q.strip()) for q in e['to'].split('/') if q.strip() and not q.strip().endswith(' Line')], line(s.coords), line(LineString(t).simplify(.2).coords)])
        pairs = [m[0] for a in pts if a['kind'] == 'platform' and floor_of.get(a['lev']) == n for m in re.finditer(r'\d, \d', a['name'])]
        if len(set(pairs)) == 2 and len(rows) == 4:  # "Platform 1, 2" on both: they are counted from the side of the first
            up = sum(r[3][1] for r in rows if r[0] == min(pairs)[0]) > sum(r[3][1] for r in rows if r[0] != min(pairs)[0])
            for i, r in enumerate(sorted(rows, key=lambda r: -r[3][1] if up else r[3][1])):
                r[0] = str(i + 1)
        twice = [r for r in rows if sum(q[:2] == r[:2] for q in rows) > 1]
        for r in twice:  # two with one number: the map is wrong, so none is told
            r[0] = ''
        if rows:
            f['plats'] = rows
        out.append(f)
    return dict(floors=out,
                runs=[[0 if k == 'escalator' else 1, d1(w), *line([a, b]), floor_of[i], d1(levels[i]['z'] - base[floor_of[i]]), floor_of[j], d1(levels[j]['z'] - base[floor_of[j]])] for k, w, a, i, b, j in runs],
                cores=[[floor_of[u['lev']], line(q.exterior.coords[:-1]), d1(levels[u['lev']]['z'] - base[floor_of[u['lev']]])] for u in cores for q in parts(u['g'].simplify(.1))
                       if q.area < .5 * sum(Polygon(g.exterior).area for g in parts(levels[u['lev']]['poly']) if g.distance(q) < .1)])


def write(src, to):
    out, notes = {}, []
    for f in json.load(open(f'{src}/venues.json'))['features']:
        p = f['properties']
        try:
            feats = {k: json.load(open(f"{src}/{p['venue_id']}_{k}.json"))['features'] for k in KINDS}
        except FileNotFoundError:
            continue
        feats['bbox'] = p['bbox']
        lon, lat = (p['bbox'][0] + p['bbox'][2]) / 2, (p['bbox'][1] + p['bbox'][3]) / 2
        kx = 111320 * math.cos(math.radians(lat))
        shops = feats['shops'] = collections.defaultdict(list)
        for o in feats['occupant_point']:
            w = SHOP.get(o['properties']['occupant_category'])
            if w:
                shops[o['properties']['level_id']].append((affinity.affine_transform(force_2d(shape(o['geometry'])), [kx, 0, 0, -110574, -lon * kx, lat * 110574]), w))
        name = re.sub(r' Station$', '', p['venue_name_en'])
        s = station(name, feats, notes)
        if s:
            out[name] = s
    json.dump(dict(format=1, credit='Map from Lands Department, CSDI Portal', stations=out), open(to, 'w'), ensure_ascii=False, separators=(',', ':'))
    print(len(out), os.path.getsize(to), *notes, sep='\n')


if __name__ == '__main__':
    {'fetch': fetch, 'write': write}[sys.argv[1]](*sys.argv[2:])
