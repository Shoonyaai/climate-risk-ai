"""Replays from 1998 on take each district's rarity from the satellite record instead of the ~50 km reanalysis grid.

The model turns an event's rain into a return period against each district's own rain climate (the GEV fits g5/g1, or
gF in India), and losses follow from that return period. A grid that reads low everywhere is harmless, but one that
smears a small, intense storm (Nova Scotia 2023 read a third of the rain gauges) makes a rare event look ordinary.
So for each replay since 1998 this:
  1. builds the same rain measure the build scripts use (eq: the rarest of the 5-day total, the 10-day total and the
     30- and 60-day soaked-ground totals, as an equivalent 5-day rain; r1: the wettest day so far) from NASA GPM IMERG
     district rain (sat_rain_hist.py), with GEV fits from IMERG's own 1998-2024 record;
  2. reads off its non-exceedance probability there, so IMERG's own bias cancels;
  3. writes back the model-scale rain with the same probability (eq = G_model^-1(p)), so the app needs no change;
  4. shows the satellite's rain in mm as the replay's daily rain.
Events before 1998 keep the reanalysis. Rewrites the replays.json files in place from a copy of the build scripts' replays (data/raw/validation/rain/power_replays,
made on the first run; delete it after rebuilding). --weight sets how far the rarity moves to IMERG's (0: none, 1: all).
Run: .venv/bin/python pipeline/rain_replays.py [uk in us ca] [--weight 0.5]
"""
import json, sys
import numpy as np, pandas as pd
from scipy.stats import norm
from rain_compare import FILE, PUB, H, gev_fit, roll
from sat_rain import INSIDE

REP = {"in": "replays.json", "uk": "uk/replays.json", "us": "us/replays.json", "ca": "ca/replays.json"}
CAP = {"in": .998, "uk": .999, "us": .999, "ca": .999}           # the build scripts' cap on rarity (1-in-500 / 1-in-1,000)

def gcdf(g, x): return np.exp(-np.maximum(1 + g[:, 2:] * (x - g[:, :1]) / g[:, 1:2], 1e-9) ** (-1 / g[:, 2:]))
def ginv(g, p, cap): p = np.clip(p, 1e-6, cap); return g[:, :1] + g[:, 1:2] * ((-np.log(p)) ** -g[:, 2:] - 1) / g[:, 2:]

ORIG = H.parent / "power_replays"                                   # the build scripts' replays, kept before the first rewrite

def blend(g, x0, gs, x1, w, cap):
    """Model-scale rain whose rarity is the probit-average of the reanalysis rarity (x0 against g) and the satellite's (x1 against gs)."""
    z0 = norm.ppf(np.clip(gcdf(g, x0), 1e-6, cap)); z1 = norm.ppf(np.clip(gcdf(gs, x1), 1e-6, cap))
    return ginv(g, norm.cdf((1 - w) * z0 + w * z1), cap).clip(0)

def run(cc, w=1.0):
    d = json.load(open(PUB / FILE[cc])); years = range(1998, 2025)
    S = np.concatenate([np.load(H / f"{cc}_{y}.npy").astype("f4").T / 10 for y in years], 1); dd = pd.date_range("1998-01-01", "2024-12-31"); yr = dd.year.values
    by = lambda a: np.stack([a[:, yr == y].max(1) for y in years], 1)
    prior, lo = .1, (-.25 if cc == "in" else -.2)
    fit = lambda a: gev_fit(a, prior) if lo == -.2 else _fit_in(a)
    r5, r10 = roll(S, 5), roll(S, 10); s5, s10 = fit(by(r5)), fit(by(r10))
    if cc != "in": s1, s30, s60 = fit(by(S)), fit(by(roll(S, 30))), fit(by(roll(S, 60)))
    gm5 = np.array(d["gF" if cc == "in" else "g5"], "f8"); gm1 = None if cc == "in" else np.array(d["g1"], "f8"); cap = CAP[cc]
    src = ORIG / REP[cc].replace("/", "_")
    if not src.exists(): ORIG.mkdir(exist_ok=True); src.write_text((PUB / REP[cc]).read_text())
    reps = json.load(open(src)); n = 0
    for r in reps:
        k = len(r["rain"]); a = pd.Timestamp(r["start"]); m = (dd >= a) & (dd < a + pd.Timedelta(days=k))
        if a < pd.Timestamp("1998-03-01"): continue                                          # needs 60 days before it
        eq0, r10_ = np.array(r["eq"], "f8").T, (np.array(r["r1"], "f8").T if "r1" in r else None)
        if cc == "in": e = np.maximum(r5[:, m], ginv(s5, gcdf(s10, r10[:, m]), cap))
        else:
            def wet(n_):
                tot, own = roll(S, n_)[:, m], roll(S * m, n_)[:, m]; return np.where(own >= .5 * tot, tot, own)
            e = np.maximum.reduce([r5[:, m], ginv(s5, gcdf(s10, r10[:, m]), cap), ginv(s5, gcdf(s30, wet(30)), cap), ginv(s5, gcdf(s60, wet(60)), cap)])
        e = np.maximum.accumulate(e, 1)
        eq = blend(gm5, eq0, s5, e, w, cap)                                                  # blended rarity, on the model's scale
        rain = S[:, m]
        box = INSIDE.get(cc, {}).get(r["id"])
        inb = np.ones(len(d["name"]), bool) if not box else ((np.array(d["lon"]) >= box[0]) & (np.array(d["lon"]) <= box[2]) & (np.array(d["lat"]) >= box[1]) & (np.array(d["lat"]) <= box[3]))
        eq *= inb[:, None]; rain = rain * inb[:, None]
        r["rain"] = np.round(rain).astype(int).T.tolist(); r["eq"] = np.round(eq).astype(int).T.tolist()
        if cc != "in":
            r1 = blend(gm1, r10_, s1, np.maximum.accumulate(S[:, m], 1), w, cap) * inb[:, None]; r["r1"] = np.round(r1).astype(int).T.tolist()
        r["rarity"] = f"NASA POWER and GPM IMERG, weight {w:g} on IMERG"; n += 1
    s = json.dumps(reps, separators=(",", ":")); (PUB / REP[cc]).write_text(s); print(cc, n, "of", len(reps), "replays now take their rarity from IMERG;", f"{len(s) / 1e3:.0f} KB")

def _fit_in(a):                                       # build.py fits with the shape clipped at -0.25, not -0.2
    import math
    from scipy.special import gamma
    x = np.sort(a, 1); n = x.shape[1]; j = np.arange(n)
    b0 = x.mean(1); b1 = (x * j / (n - 1)).mean(1); b2 = (x * j * (j - 1) / ((n - 1) * (n - 2))).mean(1)
    l1, l2, t3 = b0, 2 * b1 - b0, (6 * b2 - 6 * b1 + b0) / (2 * b1 - b0)
    c = 2 / (3 + t3) - math.log(2) / math.log(3); xi = np.clip(.4 * -(7.859 * c + 2.9554 * c * c) + .6 * .1, -.25, .3)
    xi = np.where(abs(xi) < .01, .01, xi); g = gamma(1 - xi); sc = l2 * xi / (g * (2 ** xi - 1)); return np.stack([l1 - sc * (g - 1) / xi, sc, xi], 1)

if __name__ == "__main__":
    a = sys.argv[1:]; w = float(a[a.index("--weight") + 1]) if "--weight" in a else .5
    for cc in [x for x in a if x in FILE] or list(FILE): run(cc, w)
