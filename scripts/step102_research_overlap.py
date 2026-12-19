"""Exploratory Research Network analysis of existing 2018-19 principal index stays.

Filter the original 2016-24 index cohort. Never select a new admission.
All date windows use admission as day zero and require a usable encounter ID.
Run from repository root. Private aggregate output only.
"""
import argparse
from contextlib import closing
import sqlite3

import numpy as np

if __package__:
    from . import step92_demographic_restriction_decomposition as base
else:
    import step92_demographic_restriction_decomposition as base

s88, s91 = base.s88, base.s91
YEARS = ("2018", "2019")
FAILURES = (ValueError, RuntimeError, np.linalg.LinAlgError)


def subset(x, joint):
    keep = (x.year.astype(str).isin(YEARS) & x.P.eq(1)).to_numpy()
    if joint[keep].sum() < 2 * s88.THRESHOLD:
        raise ValueError("Insufficient principal index admissions")
    return x.loc[keep].reset_index(drop=True), joint[keep]


def windows(db, cohort, bits, joint):
    # OR across modalities before counting. Keep people with no flags.
    sql = """SELECT i.patient, f.mask FROM main.idx i
             LEFT JOIN capture.flags f ON i.patient=f.patient AND i.cohort=f.cohort
             WHERE i.cohort=? AND i.principal=1 AND substr(i.start,1,4) IN (?,?)"""
    masks = {}
    for person, mask in db.execute(sql, (cohort, *YEARS)):
        masks[person] = masks.get(person, 0) | int(mask or 0)
    values = np.fromiter(masks.values(), dtype=np.int64)
    states = np.bincount([s91.rule_state(int(m), bits) for m in values], minlength=16)
    if not np.array_equal(states, joint.sum(axis=0)):
        raise ValueError("Restricted four-rule states disagree")
    day = bits.ANY_DAY0
    definitions = {
        "rule1_index_stay": bits.IMP,
        "rule2_index_stay_plus_other_day0": bits.IMP | bits.NONIMP_DAY0,
        "any_encounter_day0_only": day,
        "any_encounter_minus2_to_plus2": day | bits.ANY_PRE2 | bits.ANY_POST2,
    }
    n = len(values)
    result = {}
    for name, flag in definitions.items():
        k = int(np.count_nonzero(values & flag))
        result[name] = ({"n_with_code": k, "percent": 100*k/n}
                        if min(k, n-k) >= s88.THRESHOLD else {"status": "withheld"})
    return result


def paired(x, joint, draws, seed):
    # Reuse the Step92 two-outcome fits. Sparse exploratory outcomes cannot
    # invalidate a replicate of the primary pair.
    fields = [(f, r, a) for f, r, a in s88.COMPARISONS
              if s91.supported(x, joint, f, r, a)]
    out = {"requested": draws, "valid": 0,
           "unsupported": [f for f, r, a in s88.COMPARISONS if (f,r,a) not in fields]}
    if not fields:
        return dict(out, status="insufficient_support")

    def estimate(counts):
        model = base.fit(x, counts)
        pair = np.array([base.standardized(model, x, counts, *f) for f in fields])
        result = np.column_stack((pair, pair[:,1]-pair[:,0]))
        if not np.isfinite(result).all():
            raise ValueError("Nonfinite estimate")
        return result

    try:
        point = estimate(joint)
    except FAILURES as exc:
        return dict(out, status="point_fit_failed", error_type=type(exc).__name__)
    n = int(joint.sum())
    rng = np.random.default_rng(seed)
    prob = joint.ravel()/n
    boot = []
    for _ in range(draws):
        rep = rng.multinomial(n, prob).reshape(joint.shape)
        try:
            boot.append(estimate(rep))
        except FAILURES:
            continue
    out["valid"] = len(boot)
    ok = draws > 0 and len(boot) >= max(19, int(np.ceil(.95*draws)))
    out["status"] = "ok" if ok else ("insufficient_valid_bootstraps" if draws else "point_only")
    if ok:
        lo, hi = np.percentile(boot, [2.5,97.5], axis=0)
    out["contrasts_pp"] = {}
    for i,(field,ref,alt) in enumerate(fields):
        row = {"comparison": alt+" minus "+ref}
        for j,label in enumerate(("rule1","rule2","rule2_minus_rule1")):
            row[label] = {"estimate": float(point[i,j])}
            if ok:
                row[label]["ci95"] = [float(lo[i,j]),float(hi[i,j])]
        out["contrasts_pp"][field] = row
    return out


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--acknowledge", required=True, choices=[s88.ACK])
    parser.add_argument("--bootstrap", type=int, default=1999)
    parser.add_argument("--seed", type=int, default=20261218)
    args = parser.parse_args()
    if args.seed < 0 or not (args.bootstrap == 0 or 19 <= args.bootstrap <= 5000):
        parser.error("Use a nonnegative seed and 0 or 19-5000 resamples")
    # Step92 verifies signatures, complete source pass and four-rule totals.
    x, joint = subset(*base.load())
    _, s63, _, s68, s82 = s88.dependencies()
    def uri(path):
        return path.resolve(strict=True).as_uri()+"?mode=ro"
    with closing(sqlite3.connect(uri(s63.PRIVATE/s63.DATABASE), uri=True)) as db:
        db.execute("ATTACH DATABASE ? AS capture", (uri(s68.PRIVATE/s68.DB),))
        db.execute("PRAGMA query_only=ON")
        counts = windows(db, s82.PRIMARY, s68, joint)
    estimates = paired(x, joint, args.bootstrap, args.seed)
    report = dict(stage="STEP102_RESEARCH_NETWORK_PRIVATE_V1", seed=args.seed,
                  cohort="Original primary index in 2018-19 with principal I63, no reindexing",
                  n=int(joint.sum()), cpt14=counts, adjusted=estimates,
                  methods="Step92 additive adjustment within subset. Paired patient bootstrap assumes independent patients.",
                  limits="Admission anchor. Valid encounter IDs only. No episode validation or cross-dataset inference.",
                  disclosure="Internal only. Review cumulative disclosure before sharing.")
    path = (s88.PRIVATE_ROOT/"step102_research_overlap_private"/
            f"research_overlap_b{args.bootstrap}_s{args.seed}_LOCAL_ONLY.json")
    s88.save_private(path, report)
    print("Step102 checkpoint and restricted four-rule reconciliation: PASS")
    print("Adjusted analysis:", estimates["status"], "valid:", estimates["valid"], "/", args.bootstrap)
    print("Withheld for support:", estimates["unsupported"])
    print("Private aggregate report:", path)


if __name__ == "__main__":
    main()
