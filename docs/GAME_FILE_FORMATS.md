# ATS / ETS2 game file notes

What this project has learned about the files of American Truck Simulator and Euro Truck
Simulator 2: the map files inside the game's archives, and the save game. It is written for
other developers. The code that uses each part is named, so you can read it alongside.

- **Checked on:** game version 1.62, map file version **907**, with all map DLC, on both games.
  Offsets are from our own measurements on those files. Older or newer versions may differ.
- **Sources:** [ts-map](https://github.com/dariowouters/ts-map) by Dario Wouters (MIT) was the
  starting point for the map files. It supports the game up to 1.59, and several of its
  offsets are different in 1.62. Where this page differs from ts-map, this page is what we
  measured on 1.62.
- **Licence:** this document is under
  [Creative Commons Attribution 4.0 (CC BY 4.0)](https://creativecommons.org/licenses/by/4.0/).
  You may copy, share, translate and build on it, also in commercial work, as long as you
  credit "ATS-ETS2-Fleet-Manager (github.com/whitevamp/ATS-ETS2-Fleet-Manager)" and say if
  you changed it. The app's code stays under the repository's own licence. The facts
  themselves (offsets, layouts) are free for anyone to use in their own code. A credit to this
  project and to ts-map is welcome but not required for that.

All numbers are little-endian. `0x..` offsets are in bytes from the start of the thing named.

## Contents

- [Archives (.scs, HashFS)](#archives-scs-hashfs)
- [Name tokens](#name-tokens)
- [Map sector files](#map-sector-files-mapeuropeusasecxxxxyyyybase)
  - [Items](#items)
  - [The node table](#the-node-table)
  - [Item types we use](#item-types-we-use)
  - [Finding items without walking the file](#finding-items-without-walking-the-file)
- [Ferry connections](#ferry-connections)
- [Map scale and the real world](#map-scale-and-the-real-world)
- [Save game facts](#save-game-facts)
- [Not solved yet](#not-solved-yet)

## Archives (.scs, HashFS)

Code: `fleet_manager/hashfs.py`.

- The game's files live in `.scs` archives in the game folder: `base_map.scs`, `def.scs`,
  `dlc_*.scs` and others. Version 1 and version 2 of the HashFS format are both in use.
- Files are found by a hash of their path: **CityHash64** of the path in lower case, without
  the leading slash (`map/europe` not `/map/europe`).
- A folder is stored as a listing:
  - **v1:** text, one name per line; a name starting with `*` is a subfolder.
  - **v2:** a u32 count, then one byte per name with its length, then the names one after
    another. A name starting with `/` is a subfolder.
- Map sectors are in `base_map.scs` and in the map DLC archives (`dlc_balt.scs`,
  `dlc_iberia.scs`, `dlc_fr.scs`...). A DLC sector replaces nothing: each archive holds its
  own sectors. `base_map.scs` holds only 282 of ETS2's 1,148 sectors.

## Name tokens

Many names are stored as a **token**, a u64 holding up to 12 characters in base 38:

```
alphabet = "\0" + "0123456789abcdefghijklmnopqrstuvwxyz_"
text: repeatedly take value % 38 as the next character (first character first), value //= 38
```

`berlin`, `travemunde`, `toll_ico` and `d_a7` are all tokens. Code: `gamemap.token()`.

## Map sector files (`map/<europe|usa>/secXXXXYYYY.base`)

Code: `fleet_manager/gamemap.py`.

One file per sector, named like `sec+0000-0005.base`. Each sector also has `.aux`, `.data`,
`.desc` and `.snd` files; everything below is in `.base`.

| Offset | What |
|---|---|
| 0x00 | i32 map file version (907 for game 1.62) |
| 0x10 | u32 item count |
| 0x14 | the items, one after another |
| after the items | the node table (below) |

### Items

Every item starts the same way:

| Offset | What |
|---|---|
| +0x00 | u32 item type |
| +0x04 | u64 item id (uid) |
| +0x0C | f32 x, +0x10 f32 y (height), +0x14 f32 z: the item's spot |
| +0x34 | flags (several bytes; meaning depends on the type) |

The map plane is **x** (east) and **z** (south: z grows downwards on the map), in metres of
the game world.

Each type has its own size, and the size changes between versions. Walking item by item needs
every type's layout to be right, which is fragile across game updates. See
[Finding items without walking the file](#finding-items-without-walking-the-file) for what we
do instead.

### The node table

Roads and junctions don't hold coordinates. They name **nodes**, and the nodes are listed at
the end of the file:

| Offset | What |
|---|---|
| | u32 node count, then the nodes, **0x38 bytes each** (ts-map: 0x34, wrong for 907) |
| | then a u32 count and that many u64 ids, to the end of the file |

One node:

| Offset | What |
|---|---|
| +0x00 | u64 node id |
| +0x08 | i32 x, +0x0C i32 y, +0x10 i32 z: position in **1/256 m** |
| +0x14 | rotation: 4 × f32 quaternion, order **(w, x, y, z)** |
| +0x24 | u64 backward item: the item (road / junction) on one side |
| +0x2C | u64 forward item: the item on the other side |
| +0x34 | 4 more bytes (not needed so far) |

**Finding the table:** read from the end of the file.
1. Find the count `vc` such that the u32 at `len - 4 - 8*vc` equals `vc`; the node table ends there.
2. Walk back over 0x38-byte records while the quaternion is unit length
   (`w²+x²+y²+z² ≈ 1`).
3. Take the **longest** run whose count (the u32 just before it) matches.

A shorter match is a number that happens to sit inside the table. Taking the first match we
found left whole sectors empty. Code: `gamemap.node_table()`.

**The node's heading:** the direction the road leaves the node, on the map plane, is the
quaternion applied to (0, 0, -1):

```
vx = -2 * (x*z + w*y)
vz = -(1 - 2 * (x*x + y*y))
```

Its sign can point either way along the road; flip it to point towards the other node. With
the (w, x, y, z) order this lines up with the road 95% of the time, against 66% for (x, y, z,
w). Code: `gamemap._heading()`.

**Drawing a road:** the game draws the road between two nodes as a Hermite curve: the two
node positions, with each node's heading as a tangent, and tangent length = the distance
between the nodes. Code: `gamemap._curve()`.

### Item types we use

| Type | Item | What we read |
|---|---|---|
| 3 | road | +0x36 bit 0 = **secret road**; +0x37 bit 1 (0x02) = set on about 55% of roads, looks like town streets and depot spurs ("local") against through roads ("main"); +0x3D u64 road look token |
| 4 | prefab (junctions, depots, buildings) | its spot (+0x0C) is the prefab's **origin**, often its entrance or a corner, not its middle |
| 6 | company (depot) | +0x39 city token, +0x49 company token (swapped in ts-map's older layout), +0x41 u64 id of its prefab (within ~15 m of it) |
| 12 | city | +0x39 city token, +0x41 f32 width, +0x45 f32 height of the city area. Big cities have several; we use the middle of the largest |
| 18 | map overlay (icons on the in-game map) | +0x36 type byte, +0x39 icon token, +0x41 u64 node id |
| 19 | ferry port | +0x39 port token |

Map overlay icon tokens found on 1.62:
- **ETS2:** `toll_ico` 368, `border_ico` 164 (one per lane or direction), `weigh_ico` 32.
- **ATS:** `toll_ico` 37, `agri_check` 15.
- **Both:** road number shields, over 1,500 per game. The token is the road's name: `d_a7`
  (Germany A7), `fr_e15`, `no_e6`, `is80` (Interstate 80), `us20`, `mt200`.
- **The type byte:** bit 0 with no token means parking (ts-map); bit 4 is set on about 670
  ETS2 items, possibly landmarks or photo trophies (not checked).

### Finding items without walking the file

We find the items we need by searching for their type number (a u32), then checking the match
so that stray bytes are thrown out:

- **City / company:** the decoded token must be a city / company the game knows (from its def
  files).
- **Road / junction:** its item id must be named by some node's backward or forward item. A
  road has exactly 2 such nodes, a prefab 2 or more. Stray matches never are.
- **Map overlay:** its node id must be a real node.
- **Ferry port:** its token must be a port name from `def/ferry/*.sui`.

Results on 1.62:

| | ETS2 | ATS |
|---|---|---|
| Sectors | 1,148 | 925 |
| Nodes | 835,000 | 903,000 |
| Roads | 258,000 | 225,000 |
| Junctions | 75,000 | 85,000 |
| Cities found | 392 of 399 | 290 of 297 |
| Company depots | 1,886 | 2,186 |
| Reading everything | about 12 s | about 12 s |

The missing cities are ferry ports and map labels that have no city item (europoort, ijmuiden,
kapikule), and a few that are in the game's list but not placed on the map.

## Ferry connections

- **Ports:** the names of `def/ferry/*.sui` in `def.scs` and the DLC archives (`calais.sui`,
  `ancona.dlc_it.sui` ...). A port's position comes from its map item (type 19); each port has
  exactly one.
- **Routes:** `def/ferry/connection/<a>_<b>.sii`, plain text:

```
ferry_connection : conn.helsinki.travemunde {
	price: 2525
	time: 1770
	distance: 1255
	connection_positions[0]: (11597040, 0, -14143756)   <- x, y, z in 1/256 m
	connection_directions[0]: (0.549942, 0.031625, 0.834604)
	...
}
```

- **Order:** the way points run from the first named port to the second. A route is usually
  listed both ways (`a_b` and `b_a`).
- **Gaps are normal:** the way points don't always reach the ports. Some routes have a single
  point in the middle of the sea (Gdansk–Nynashamn), so draw port, way points, port.
- **Trains:** the Channel Tunnel is a "ferry" too (`tunnel_c`, `tunnel_d`).

## Map scale and the real world

- **Scale:** the game world is about 1:19.4 (ETS2) and 1:19.6 (ATS) of the real distance.
- **Placing real-world data:** to lay a real map (coasts, borders) over the game's layout, a
  single stretch (affine) is not enough. Its median error is 109 km for ETS2 and 63 km for ATS,
  and about 900 km for Iceland.
- **What works:** pin every city found in both the game and a real town list, cut the plane
  into triangles between them (Delaunay), and stretch each triangle on its own (a "rubber
  sheet"). Code: `gamemap.RubberSheet`. Between towns the coast is still only roughly the
  game's.

## Save game facts

Code: `fleet_manager/career.py`, `fleet_manager/savegame.py`. Saves are SII text (decrypted
first if needed).

- **One unit tree:** the save must be a single tree reachable from the `economy` unit. Units
  nothing points to make the game refuse the save ("There are multiple unit trees"). When you
  remove something, remove the units only it pointed to.
- **The current job:** `player.current_job` points to a `player_job` unit with these fields:
  - `cargo`;
  - `source_company` / `target_company`, written as `company.volatile.<company>.<city>`;
  - `planned_distance_km`;
  - `time_upper_limit` (4294967295 = no deadline);
  - `company_truck`, `company_trailer`, `special`.
- **Kinds of job:**

| Kind | How to tell |
|---|---|
| Special transport | `special` set |
| Quick job | `company_truck` set |
| Cargo market | `company_trailer` null |
| Freight market | otherwise |

  ATS car jobs use a `player_car_job` unit.
- **The GPS route** lives in the `economy` unit:
  - `stored_gps_behind_waypoints` and `stored_gps_ahead_waypoints` hold the route
    (`gps_waypoint_storage` units). Empty both when cancelling a job, or the route stays on
    the map.
  - `stored_gps_avoid_waypoints` and `stored_gps_waypoints_history` are the player's own;
    keep them.
- **Quick travel on load:** `player.schedule_quick_travel: true` with
  `schedule_transfer_to_hq: false`. The game says "Game change detected", cancels unfinished
  deliveries without a penalty, and shows its quick travel map, once per vehicle (truck, then
  coach).
- **Steam Cloud:** a profile with cloud sync on can have its local save replaced by the cloud
  copy. The player can turn it off per profile in the game: edit the profile, Connectivity,
  untick "Steam cloud synchronisation".

## Not solved yet

- **Prefab definitions (`.ppd`):** each junction's real lanes, a depot's outline and its spawn
  points (garage, service, fuel, dealer, recruitment, parking). ts-map's `TsPrefab` reads an
  older version. Until then we draw junctions as straight lines from each road end to the
  middle, and depot pins sit at the prefab's origin.
- **ATS weigh stations** aren't map overlay items; they're probably prefab spawn points.
- **The type byte of map overlays:** which bits mean landmark, photo trophy or viewpoint.
- **Map areas (type 34?):** the in-game map's filled shapes. They might give the game's own
  coastline.
