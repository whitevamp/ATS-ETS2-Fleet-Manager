"""EXPERIMENT: compare the game's city positions (tools/game_map_probe.py) with the real-world ones
in fleet_manager/data/map_<game>.json.gz: fits one straight stretch (affine) and says how far
cities still sit from their real spot.

    python tools/game_map_compare.py "<app folder>" ETS2 ets2_positions.json
"""
import sys, json, gzip, math
app, game, gm = sys.argv[1], sys.argv[2], sys.argv[3]
real = json.load(gzip.open(f"{app}/fleet_manager/data/map_{game.lower()}.json.gz"))["cities"]
g = json.load(open(gm))["cities"]
both = [c for c in g if c in real]
print(f"{game}: cities in both {len(both)} (game {len(g)}, real list {len(real)})")
lat0 = sum(real[c][0] for c in both) / len(both)
def km(c):  # real position as km on a flat local map
    la, lo = real[c]
    return (lo * 111.32 * math.cos(math.radians(lat0)), la * 110.57)
def solve(A, b):  # least squares via normal equations, 3 unknowns
    n = len(A[0]); M = [[sum(r[i]*r[j] for r in A) for j in range(n)] for i in range(n)]
    v = [sum(r[i]*y for r, y in zip(A, b)) for i in range(n)]
    for i in range(n):
        p = max(range(i, n), key=lambda r: abs(M[r][i])); M[i], M[p] = M[p], M[i]; v[i], v[p] = v[p], v[i]
        for r in range(n):
            if r != i:
                f = M[r][i] / M[i][i]; M[r] = [a - f*bb for a, bb in zip(M[r], M[i])]; v[r] -= f * v[i]
    return [v[i] / M[i][i] for i in range(n)]
A = [[g[c][0], g[c][1], 1] for c in both]
px = solve(A, [km(c)[0] for c in both]); pz = solve(A, [km(c)[1] for c in both])
err = sorted(((math.hypot(px[0]*g[c][0]+px[1]*g[c][1]+px[2]-km(c)[0], pz[0]*g[c][0]+pz[1]*g[c][1]+pz[2]-km(c)[1]), c) for c in both))
scale = math.sqrt(abs(px[0]*pz[1]-px[1]*pz[0]))
print(f"  one straight stretch (affine): 1 game metre = {scale*1000:.1f} real metres (map scale about 1:{scale*1000:.0f})")
print(f"  how far cities then sit from their real spot: median {err[len(err)//2][0]:.0f} km, 90% within {err[int(len(err)*.9)][0]:.0f} km, worst {err[-1][0]:.0f} km")
print("  worst:", [(c, round(e)) for e, c in err[-6:]])
