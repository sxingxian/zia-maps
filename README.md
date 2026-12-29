# zia-maps

Builds the 3D country map packs for the Zia app from OpenStreetMap data, with Blender.

Every country is built ahead of time, once a month, by GitHub Actions. Each build is published
as a GitHub Release, which is the full catalogue. The app never downloads from here: the Zia
Worker copies a pack into R2 the first time someone needs it, and phones download from R2.

## How a pack is built

`.github/workflows/build-packs.yml`, one run per country in `countries.json`:

1. **Prepare:** download the country's Geofabrik extract (checked against its MD5) and the
   coastline polygons from osmdata.openstreetmap.de. Cut the country out with its OSM boundary
   (the admin_level 2 relation with its ISO code) (`pipeline/boundary.py`), so neighbours sharing the extract stay out.
   `pipeline/regions.py` then splits the country into regions small enough for one runner
   (squares from 256 km down to 8 km, by count of buildings and roads; open sea is skipped).
   Each region is a parallel job that builds the area and street levels; one more job builds the
   island level for the whole country from big features only. All share the country's origin,
   so their tiles line up. Regions upload to a draft release; the last job joins them.
2. `pipeline/extract.py` keeps buildings (height from `height`, `building:levels`, or a default
   by type), roads, parks, water, trees and land, in local metres around the country's centre.
3. `pipeline/build.py` runs Blender (the `bpy` module, headless) and writes a glb per tile for
   each zoom level:

   | Level  | Tile   | What it keeps |
   |--------|--------|---------------|
   | island | 16 km  | land, big parks and water, main roads, towers of 30 m and up |
   | area   | 2 km   | every building over 60 m², roads down to residential |
   | street | 500 m  | everything, plus tree positions; only where there are 25+ buildings in the tile |

   A country with `"detail": true` in `countries.json` (Singapore) gets its street level from
   `pipeline/detail.py` instead: painted road lines, kerbs, pavements, courts, pools, covered walkways,
   car parks with their bays, bus stops, traffic signals, lamp posts and playgrounds, and housing blocks with their true floors, corridors and block numbers. `pipeline/fetch_detail.sh`
   fetches the open data for it. What no open data has (most wall colours, lawns inside estates, where most
   trees stand) is filled in; the head of `detail.py` lists it.

   The world view is the shared globe in the app, not part of a country pack.

   Buildings (`pipeline/buildings.py`):
   - **Parts:** where a building is mapped in parts (podium, tower, crown with `building:part`,
     `min_height`), the parts are built instead of the outline.
   - **Roofs:** `roof:shape` gabled, hipped, pyramidal and dome are built. Untagged small low houses
     (shophouses, terraces, landed homes) get pitched tile roofs. Flat roofs get a 1 m parapet and, on
     big roofs, rooftop plant boxes (street level only).
   - **Looks:** each building gets a style (tower, office, residential, hdb, house, industrial, civic)
     and a colour (`building:colour`, else a palette per style) in `COLOR_0`.
   - **Uses:** most buildings are only `building=yes`. What one is for comes from its other tags, a point in it,
     the grounds around it or Singapore's land use plan (`pipeline/uses.py`). Places of worship (by faith and by the
     custom of the country), stadiums, sports halls, carparks, stations, towers and tanks get the usual shape of
     such a building (`pipeline/shapes.py`): made for its size and place, not a copy of the real one.

   Materials are the contract with the app: `land`, `green`, `water`, `road`, `road_major`,
   `wall_<style>`, `roof`, `roof_pitched`, `plant`. The app draws windows and floor lines on
   `wall_*` with a shader (from each wall's position and direction), so they add no geometry.
   `tests/render_check.py` previews tiles the same way.

   Trees (street level, as instances in `street.json`): mapped `natural=tree`, trees scattered in
   parks and woods (not fields, lawns or pitches), and street trees along ordinary roads.
4. `pipeline/compress.mjs` Draco-compresses each tile (the `bpy` wheel ships without Draco,
   so Blender prints a harmless "Draco is not available" line at start).
5. `pipeline/package.py` joins the regions and cuts each level into square zip blocks by size:
   a block starts at 256×256 tiles and splits into four until it is under 8 MB (or one tile), so
   the countryside stays in a few light blocks and a city becomes many phone-sized downloads.
   Each zip holds `index.json` (its tiles' positions, sizes, SHA-256, street trees, and the stations and bus stops in them, `stops.py`).
   `manifest.json` (format 4) lists the archives (`lod`, `size`, `block`, `bytes`, SHA-256) and is
   signed into `manifest.sig` with Ed25519. A tile (i, j) is in the archive of its level whose
   `block` equals (⌊i/size⌋, ⌊j/size⌋). Archives are not release files of their own (GitHub allows
   1,000 files per release and 1,000 API requests an hour): they sit end to end in a few
   `<cc>_N.pack` files under 1.9 GB, and each manifest entry gives its `pack`, `offset` and
   `bytes`. The Zia server fetches one archive with an HTTP Range request and caches it in R2. A
   release holds only `manifest.json`, `manifest.sig` and the packs.

**Coordinates:** metres east (x) and north (y) of the pack's `origin_lonlat`, in WGS84
ellipsoidal Mercator with true scale at the origin's latitude (`pipeline/geo.py` `Proj`). It is
conformal, so buildings keep their shape across a whole country; the app must use the same
formula to place GPS positions on the map.

Lighting isn't baked: the phone lights tiles live from the real sun and moon.

## Running it

- **Every month:** automatic, on the 3rd at 02:00 Singapore time (`monthly.yml` starts one run
  per country).
- **By hand:** Actions → Build map pack → Run workflow, with a country code such as `SG`.
- **Add a country:** add it to `countries.json` with its Geofabrik path and bounding box.
- Each country keeps its two newest releases. Older ones are deleted.

## Bus timetables

`bus/` turns public bus timetables (GTFS) into small files that the app keeps for use without a connection. The workflow
**Bus timetables** looks every day and publishes a release such as `bus-my-2026.12.28-7` once a week, or sooner when a
timetable is about to end. `bus/feeds.json` lists the services of each country, `bus/timetable.py` explains the file
format, and a timetable that fails is replaced by the one of the release before. Malaysia's data comes from data.gov.my
(CC BY 4.0), which takes 4 calls a minute.

Hong Kong and London tell the times stop by stop: `bus/hongkong.py` and `bus/london.py` collect their stops and lines,
and the app asks for the times. Hong Kong's green minibuses ("GMB-1") and MTR buses are in its file too. London (TfL) answers 50 questions a minute without a key, so its file takes some 15 minutes.
For Taipei and New Taipei `bus/taipei.py` does the same, and adds `at.json`, with which our server finds a stop in the
times that the two cities publish in one piece.

`bus/trains.py` writes the train lines, stations and exits of Singapore, Hong Kong, Taipei and Kuala Lumpur from
OpenStreetMap (release `trains-<country>-<version>`, made by the workflow of the roads). How long a train takes comes
from the length of its track; how often it comes is written in the script, with where that was read.

## Trains

`bus/rails.py` writes the metro, light rail and tram lines of every country from OpenStreetMap, one release
`rails-<version>` for all of them (workflow **Rails**, once a month). Once a week `bus/rails_times.py` puts the public
timetables of `bus/rails_feeds.json` on those lines (`fr-times.json`). A timetable goes into that list only after its
terms were read: Zia has a paid plan, so they must allow commercial use, and "credit" is what the app shows. Read, and
not used: Turin (not for commercial use), Lyon and Paris (their licence asks for more than a credit, and Lyon wants an
account), Vancouver (its operator must be told first), Montreal (no apps about the times of its metro).
`bus/halls_hongkong.py` writes the plan of every MTR station (`hk-halls.json`: floors, walls, stairs, escalators, lifts, gates,
shops and platforms) from the Lands Department's 3D Indoor Map, which is free for any use once it is named. It runs with the
monthly build, or with `halls` ticked. No plan of that kind was found yet for other cities.
`bus/rails_london.py` gives the stations of London the numbers with which the app asks for live times.

To try the builder: `bus/fetch.sh MY zips live && mkdir -p prev && python3 bus/publish.py MY zips prev out`.

## Roads

`roads/` builds what the app needs to find a way without asking a server: the roads as tiles of the
[Valhalla](https://github.com/valhalla/valhalla) route finder (MIT), and the names of places. The workflow **Roads**
publishes a release such as `roads-sg-2026.12.25-3` every month. `roads/areas.json` lists the areas; `roads/build.py`
and `roads/names.py` explain the files. Before publishing, it drives across the area once and stops if the way is
missing or has a wrong length.

## One-time setup: signing key

On your own computer, in this repo:

```sh
pip install cryptography
python pipeline/keygen.py
```

It prints a private key. Add it as the repository secret `ZIA_MAP_SIGNING_KEY`
(Settings → Secrets and variables → Actions), then clear it from your terminal. Commit the
`keys/manifest-public.pem` it wrote. Until the secret exists, packs are built unsigned.

## Testing

`tests/run.sh` runs the whole pipeline on a small made-up town (no real data) and checks the
result, including that a changed manifest fails its signature check. It runs on every PR.

```sh
pip install -r requirements.txt && npm ci && tests/run.sh
```

## Data licence

Map data © OpenStreetMap contributors, available under the
[Open Database License](https://www.openstreetmap.org/copyright). The app must show this
credit wherever the map is shown.

Singapore's street level also contains information from LTA Lane Marking, LTA Kerb Line, LTA Bus Stop, LTA Traffic Signal Aspect, URA Master Plan 2019 Land Use, HDB Property
Information and HDB Car Parks Outlines, accessed on the day of each build from [data.gov.sg](https://data.gov.sg), which is made available under
the terms of the [Singapore Open Data Licence version 1.0](https://data.gov.sg/open-data-licence). The manifest's
`attribution` holds the notice, and the app must show it with that map.

## Known limits

- Projection is a simple equirectangular around each country's centre: accurate for
  Singapore, but large countries need a proper per-country projection before they're added.
- Ground is flat (no terrain heights yet).
- One runner builds a whole country, so very large countries will need splitting into regions
  to stay under GitHub's 6 hour job limit.
