"""Final review, batch P: compare two demo runs (before / after) leaf by leaf where a user sees it: the fitted priors, and in stage 1 and stage 1b every
vehicle's and link's verdict, k_fail, n, p_fail and interval, and the failure-mode counts.  python p_demo_cmp.py /data/runs/<before> /data/runs/<after>"""
import json
import pathlib
import sys

a, b = (pathlib.Path(x) for x in sys.argv[1:3])


def j(run, *p):
    f = run.joinpath(*p)
    return json.loads(f.read_text()) if f.is_file() else None


def show(label, x, y):
    same = "same" if x == y else "MOVED"
    print(f"{same:5} {label}: {x} -> {y}")


for k in ("wind_speed_bias", "wind_speed_noise", "wind_direction_bias", "wind_direction_noise"):
    pa, pb = j(a, "ingest", "priors_fitted.json") or {}, j(b, "ingest", "priors_fitted.json") or {}
    show(f"priors {k}", {q: pa.get(k, {}).get(q) for q in ("mean", "value", "value_hi95", "tau_h")}, {q: pb.get(k, {}).get(q) for q in ("mean", "value", "value_hi95", "tau_h")})
show("env_sigmas_fitted", j(a, "ingest", "env_sigmas_fitted.json"), j(b, "ingest", "env_sigmas_fitted.json"))
for st in ("stage1", "stage1b"):
    sa, sb = j(a, st, "summary.json"), j(b, st, "summary.json")
    if sa is None or sb is None:
        print(f"{st}: missing in one run")
        continue
    for grp in ("vehicles", "links"):
        for k in sorted(set(sa["summary"][grp]) | set(sb["summary"][grp])):
            x, y = sa["summary"][grp].get(k, {}), sb["summary"][grp].get(k, {})
            pick = lambda d: {q: (d.get("verdict") or {}).get(q) if isinstance(d.get("verdict"), dict) else d.get(q)
                              for q in ("verdict", "k_fail", "n", "p_fail", "fail_lo", "fail_hi")}
            show(f"{st} {grp[:-1]} {k}", pick(x), pick(y))
            if "modes" in x or "modes" in y:
                show(f"{st} {k} modes", x.get("modes"), y.get("modes"))
ra, rb = j(a, "report", "report.json"), j(b, "report", "report.json")
if ra and rb:
    for k in sorted(ra.get("vehicles", {})):
        va, vb = ra["vehicles"][k], rb["vehicles"].get(k, {})
        show(f"report vehicle {k}", (va.get("verdict"), (va.get("k_fail") or {}).get("value"), (va.get("n") or {}).get("value")),
             (vb.get("verdict"), (vb.get("k_fail") or {}).get("value"), (vb.get("n") or {}).get("value")))
    for k in sorted(ra.get("links", {})):
        la, lb = ra["links"][k], rb["links"].get(k, {})
        show(f"report link {k}", (la.get("verdict"), (la.get("k_fail") or {}).get("value"), (la.get("n") or {}).get("value")),
             (lb.get("verdict"), (lb.get("k_fail") or {}).get("value"), (lb.get("n") or {}).get("value")))
