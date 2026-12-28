"""W9: estimated capture by two-source agreement on the open MIMIC-IV demo 2.2 (evidence only; aggregate counts only).

Does a source that observes a period record what happens in it? Within ICU stays, this compares
- family L: charted laboratory results (icu/chartevents, A) against hosp/labevents (B), per result;
- family D: ICU drug administrations (icu/inputevents, A) against hosp/emar (B), per (stay, drug) exposure;
and reports, per pair, the share of B's units that A recorded (p_A = m / n_B, the classified quantity), p_B = m / n_A,
Chapman's population estimate, patient-clustered bootstrap and Clopper-Pearson intervals, a wording class read on the more
conservative envelope of the two, and a closed list of sensitivity cells. The analysis plan was fixed and reviewed before
the data was seen (plan v2.1, frozen 2026-12-28); every rule below is that plan's, by section.

It changes no rule, answer, coverage rule or served result, reads labevents for counts only (issue C1), and writes no
subject, admission or stay id, no timestamp, no per-patient value and no local path. Standard library only, and no
repository imports, so the producer's closure is this file; the report binds this file and the pin.

    python -I tools/w9_capture.py --icu-dir ~/.ptm-mimic-demo/icu --hosp-dir ~/.ptm-mimic-demo-w9/hosp \
        --output verification/w9-capture-report.json
"""
import argparse
import bisect
import csv
import datetime
import gzip
import hashlib
import json
import math
import platform
import random
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PROFILE = 'w9-capture-1.0'
REPORT = 'verification/w9-capture-report.json'
PIN = 'data/w9-capture-demo-pin.json'
THIS = 'tools/w9_capture.py'
SEED = 20261228
REPLICATES = 2000
W_PRIMARY = 60          # minutes (plan 2.1)
TOLERANCES = (0, 15, 240)  # S1
ALPHA = 0.05
FLOOR = {'m': 7, 'n_A': 10, 'n_B': 10, 'patients': 5, 'max_dropped_share': 0.05}   # plan 4
FEED_THRESHOLD = 0.95
NEAR_ALL, WELL_BELOW = 0.95, 0.90

# Plan 2.1. (pair, analyte, chart itemids, chart label, lab itemids, lab label text, fluid, unit, role)
L_PAIRS = (
    ('L1', 'creatinine', (220615,), 'Creatinine (serum)', (50912,), 'Creatinine', 'Blood', 'mg/dL', 'primary'),
    ('L2', 'potassium', (227442,), 'Potassium (serum)', (50971,), 'Potassium', 'Blood', 'mEq/L', 'secondary'),
    ('L3', 'sodium', (220645,), 'Sodium (serum)', (50983,), 'Sodium', 'Blood', 'mEq/L', 'secondary'),
    ('L4', 'hemoglobin', (220228,), 'Hemoglobin', (51222,), 'Hemoglobin', 'Blood', 'g/dL', 'secondary'),
    ('L5', 'BUN', (225624,), 'BUN', (51006,), 'Urea Nitrogen', 'Blood', 'mg/dL', 'secondary'),
    ('L6', 'platelets', (227457,), 'Platelet Count', (51265,), 'Platelet Count', 'Blood', 'K/uL', 'secondary'),
    ('L7', 'WBC', (220546,), 'WBC', (51301,), 'White Blood Cells', 'Blood', 'K/uL', 'secondary'),
    ('L8', 'lactate', (225668,), 'Lactic Acid', (50813,), 'Lactate', 'Blood', 'mmol/L', 'secondary'),
    ('L9', 'whole-blood potassium', (227464,), 'Potassium (whole blood)', (50822,), 'Potassium, Whole Blood', 'Blood', 'mEq/L',
     'secondary'),
    ('L10', 'whole-blood sodium', (226534,), 'Sodium (whole blood)', (50824,), 'Sodium, Whole Blood', 'Blood', 'mEq/L', 'secondary'),
)
# S4: one-sided B additions (no chart counterpart), declared "can only lower p_A".
S4_ADDITIONS = {'L4': ((50811, 'Hemoglobin', 'Blood'),), 'L7': ((51300, 'WBC Count', 'Blood'),)}

# Plan 2.2. (pair, drug, regex for d_items labels and emar medication, expected inputevents itemids, role)
D_PAIRS = (
    ('D1', 'norepinephrine', r'\bnorepinephrine\b', (221906,), 'primary'),
    ('D2', 'phenylephrine', r'\bphenylephrine\b', (221749, 229630, 229631, 229632), 'secondary'),
    ('D3', 'propofol', r'\bpropofol\b', (222168,), 'secondary'),
    ('D4', 'vasopressin', r'\bvasopressin\b', (222315,), 'secondary'),
    ('D5', 'dexmedetomidine', r'\bdexmedetomidine\b|\bprecedex\b', (225150, 229420), 'secondary'),
)
NOT_ANALYSED_DRUGS = {d: 'route ambiguity (D-W9-3)' for d in ('heparin', 'insulin', 'fentanyl', 'midazolam', 'epinephrine')}
ROUTE_EXCLUSION = {'phenylephrine': r'ophth|ophthalmic|nasal|spray|drop|cream|ointment|supp|topical|\d(\.\d+)?\s*%'}
CLEAN_GENERIC = r'^phenylephrine( hcl)?$'
IV_MARKERS = (r'\biv\b|infusion|drip|gtt|\bmcg/min\b|\bmcg/kg/min\b|\bin (ns|d5w)\b|\bpush\b|\bbolus\b|premix|/250|/500'
              r'|\binj(ection)?\b|\bvial\b|\bmg/ml\b|\bmcg/ml\b|\bsyringe\b')
CLEANLINESS_DRUGS = ('phenylephrine',)

# Plan 2.2 (B3, R3): trimmed, case-sensitive full match. The excluded prefix rule `^(Delayed )?Not ` is written as a full match
# of `(Delayed )?Not .*`, which is the same set.
STATUS_INCLUDED = (r'(Delayed )?(Administered|Started|Restarted|Rate Change|New Bag|Bolus from IV Drip|Partial Administered)'
                   r'( in Other Location)?')
STATUS_INCLUDED_EXACT = ('Documented in O.R. Holding',)
STATUS_EXCLUDED = r'(Delayed )?Not .*'
STATUS_EXCLUDED_EXACT = ('Hold Dose', 'Delayed', 'Stopped', 'Stopped - Unscheduled', 'Stopped in Other Location', 'Delayed Stopped',
                         'Confirmed', 'Delayed Confirmed', 'Flushed', 'Delayed Flushed', 'Removed', 'Delayed Removed', 'Applied',
                         'Infusion Reconciliation', 'Assessed')
UNCLASSIFIED_MAX_SHARE = 0.01

# Plan 5, S8 (exact strings; R4).
CAREUNIT_STRATUM = {
    'Cardiac Vascular Intensive Care Unit (CVICU)': 'cardiac', 'Coronary Care Unit (CCU)': 'cardiac',
    'Medical Intensive Care Unit (MICU)': 'medical', 'Medical/Surgical Intensive Care Unit (MICU/SICU)': 'medical',
    'Surgical Intensive Care Unit (SICU)': 'surgical', 'Trauma SICU (TSICU)': 'surgical',
    'Neuro Surgical Intensive Care Unit (Neuro SICU)': 'surgical',
    'Neuro Intermediate': None, 'Neuro Stepdown': None,
}
STRATA = ('cardiac', 'medical', 'surgical')

_INC = re.compile(STATUS_INCLUDED)
_EXC = re.compile(STATUS_EXCLUDED)


class Stop(Exception):
    """A stop condition of the plan: the run ends with no report."""


# ---------------------------------------------------------------------------------------------------------------- reading


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for chunk in iter(lambda: f.read(1 << 20), b''):
            h.update(chunk)
    return h.hexdigest()


def rows(path):
    with gzip.open(path, 'rt', newline='', encoding='utf-8') as h:
        yield from csv.DictReader(h)


def count_records(path):
    with gzip.open(path, 'rt', newline='', encoding='utf-8') as h:
        r = csv.reader(h)
        next(r, None)
        return sum(1 for _ in r)


def seconds(text):
    return int(datetime.datetime.fromisoformat(text.strip()).replace(tzinfo=datetime.timezone.utc).timestamp())


def inside_repo(path):
    p = Path(path).expanduser().resolve()
    return p == ROOT or ROOT in p.parents


def locate(pin, icu_dir, hosp_dir):
    for d in (icu_dir, hosp_dir):
        if inside_repo(d):
            raise Stop('INPUT_IN_REPOSITORY')
    paths, inputs = {}, {}
    for table, spec in sorted(pin['files'].items()):
        rel = spec['released_path']
        base = Path(icu_dir if rel.startswith('icu/') else hosp_dir).expanduser()
        path = base / Path(rel).name
        if not path.is_file():
            raise Stop(f'PIN_MISMATCH:{table}')
        digest = sha256_file(path)
        if digest != spec['file_sha256']:
            raise Stop(f'PIN_MISMATCH:{table}')
        n = count_records(path)
        if spec.get('rows') is None or n != spec['rows']:
            raise Stop(f'PIN_MISMATCH:{table}')
        paths[table] = path
        inputs[table] = {'released_path': rel, 'sha256': digest, 'rows': n}
    return paths, inputs


# ---------------------------------------------------------------------------------------------------------------- classes


def status_class(text):
    t = (text or '').strip()
    if _INC.fullmatch(t) or t in STATUS_INCLUDED_EXACT:
        return 'included'
    if _EXC.fullmatch(t) or t in STATUS_EXCLUDED_EXACT:
        return 'excluded'
    return 'unclassified'


def drug_of(medication, compiled):
    """The drug a medication string matches (after the route exclusion), or (None, excluded_drug) if a route rule removed it."""
    med = medication or ''
    for drug, rx in compiled:
        if rx.search(med):
            ex = ROUTE_EXCLUSION.get(drug)
            if ex and re.search(ex, med, re.I):
                return None, drug
            return drug, None
    return None, None


def clean_string(s):
    t = s.strip()
    return bool(re.fullmatch(CLEAN_GENERIC, t, re.I) or re.search(IV_MARKERS, t, re.I))


# ---------------------------------------------------------------------------------------------------------------- statistics


def max_matching(a, b, w):
    """Maximum one-to-one matching size between sorted time lists a, b with |a_i - b_j| <= w (two-pointer; plan 2.1)."""
    i = j = m = 0
    while i < len(a) and j < len(b):
        if abs(a[i] - b[j]) <= w:
            m += 1
            i += 1
            j += 1
        elif a[i] < b[j]:
            i += 1
        else:
            j += 1
    return m


def chapman(nA, nB, m):
    return (nA + 1) * (nB + 1) / (m + 1) - 1


def chapman_var(nA, nB, m):
    return (nA + 1) * (nB + 1) * (nA - m) * (nB - m) / ((m + 1) ** 2 * (m + 2))


def _betacf(a, b, x):
    qab, qap, qam = a + b, a + 1, a - 1
    c, d = 1.0, 1 - qab * x / qap
    d = 1 / (d if abs(d) > 1e-300 else 1e-300)
    h = d
    for m in range(1, 1000):
        m2 = 2 * m
        aa = m * (b - m) * x / ((qam + m2) * (a + m2))
        d = 1 + aa * d
        d = 1 / (d if abs(d) > 1e-300 else 1e-300)
        c = 1 + aa / c
        c = c if abs(c) > 1e-300 else 1e-300
        h *= d * c
        aa = -(a + m) * (qab + m) * x / ((a + m2) * (qap + m2))
        d = 1 + aa * d
        d = 1 / (d if abs(d) > 1e-300 else 1e-300)
        c = 1 + aa / c
        c = c if abs(c) > 1e-300 else 1e-300
        delta = d * c
        h *= delta
        if abs(delta - 1) < 1e-15:
            break
    return h


def betainc(a, b, x):
    """Regularised incomplete beta I_x(a, b)."""
    if x <= 0:
        return 0.0
    if x >= 1:
        return 1.0
    lbt = math.lgamma(a + b) - math.lgamma(a) - math.lgamma(b) + a * math.log(x) + b * math.log(1 - x)
    if x < (a + 1) / (a + b + 2):
        return math.exp(lbt) * _betacf(a, b, x) / a
    return 1 - math.exp(lbt) * _betacf(b, a, 1 - x) / b


def beta_quantile(p, a, b):
    lo, hi = 0.0, 1.0
    for _ in range(200):
        mid = (lo + hi) / 2
        if betainc(a, b, mid) < p:
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2


def clopper_pearson(x, n, alpha=ALPHA):
    if n == 0:
        return None
    lower = 0.0 if x == 0 else beta_quantile(alpha / 2, x, n - x + 1)
    upper = 1.0 if x == n else beta_quantile(1 - alpha / 2, x + 1, n - x)
    return [lower, upper]


def percentile(sorted_values, q):
    """Linear interpolation between order statistics (type 7)."""
    k = len(sorted_values)
    if k == 0:
        return None
    pos = (k - 1) * q
    lo = math.floor(pos)
    hi = min(lo + 1, k - 1)
    return sorted_values[lo] + (sorted_values[hi] - sorted_values[lo]) * (pos - lo)


def draw_resamples(n_subjects, seed=SEED, replicates=REPLICATES):
    """Plan 3 item 3 (S1): drawn once, shared by every pair and cell."""
    rng = random.Random(seed)
    out = []
    for _ in range(replicates):
        counts = [0] * n_subjects
        for _ in range(n_subjects):
            counts[rng.randrange(n_subjects)] += 1
        out.append(counts)
    return out


def r4(x):
    return None if x is None else round(x, 4)


def r2(x):
    return None if x is None else round(x, 2)


def word_class(lower, upper):
    if lower is not None and lower >= NEAR_ALL:
        return 'recorded nearly all'
    if upper is not None and upper < WELL_BELOW:
        return 'recorded well below all'
    return 'inconclusive at this sample size'


def estimate(per_subject, resamples):
    """per_subject: list (index = sorted subject position) of (n_A, n_B, m). Every quantity of plan 3 and 4."""
    nA = sum(t[0] for t in per_subject)
    nB = sum(t[1] for t in per_subject)
    m = sum(t[2] for t in per_subject)
    patients = sum(1 for t in per_subject if t[2] > 0)
    active = [(i, t) for i, t in enumerate(per_subject) if t != (0, 0, 0)]
    pa_reps, pb_reps, n_reps, dropped = [], [], [], 0
    for counts in resamples:
        sa = sb = sm = 0
        for i, (a, b, mm) in active:
            c = counts[i]
            if c:
                sa += c * a
                sb += c * b
                sm += c * mm
        if sb == 0:
            dropped += 1
        else:
            pa_reps.append(sm / sb)
        if sa:
            pb_reps.append(sm / sa)
        n_reps.append(chapman(sa, sb, sm))
    pa_reps.sort()
    pb_reps.sort()
    n_reps.sort()
    dropped_share = dropped / len(resamples) if resamples else 0.0
    out = {'n_A': nA, 'n_B': nB, 'm': m, 'unmatched_A': nA - m, 'unmatched_B': nB - m, 'matched_patients': patients,
           'bootstrap_dropped': dropped}
    reasons = []
    if m < FLOOR['m']:
        reasons.append(f"m < {FLOOR['m']}")
    if nA < FLOOR['n_A']:
        reasons.append(f"n_A < {FLOOR['n_A']}")
    if nB < FLOOR['n_B']:
        reasons.append(f"n_B < {FLOOR['n_B']}")
    if patients < FLOOR['patients']:
        reasons.append(f"matched units from < {FLOOR['patients']} patients")
    if dropped_share > FLOOR['max_dropped_share']:
        reasons.append('bootstrap unstable (> 5% replicates with n_B = 0)')
    out['estimable'] = not reasons
    out['not_estimable_reasons'] = reasons
    if reasons:
        out['wording_class'] = 'not estimable'
        return out
    pa, pb = m / nB, m / nA
    boot_a = [percentile(pa_reps, ALPHA / 2), percentile(pa_reps, 1 - ALPHA / 2)]
    boot_b = [percentile(pb_reps, ALPHA / 2), percentile(pb_reps, 1 - ALPHA / 2)]
    cp_a, cp_b = clopper_pearson(m, nB), clopper_pearson(m, nA)
    env = [min(boot_a[0], cp_a[0]), max(boot_a[1], cp_a[1])]
    n_hat = chapman(nA, nB, m)
    out.update({
        'p_A': r4(pa), 'p_A_bootstrap_95': [r4(v) for v in boot_a], 'p_A_clopper_pearson_95': [r4(v) for v in cp_a],
        'p_A_classifying_envelope_95': [r4(v) for v in env],
        'p_B': r4(pb), 'p_B_bootstrap_95': [r4(v) for v in boot_b], 'p_B_clopper_pearson_95': [r4(v) for v in cp_b],
        'chapman_N': r2(n_hat), 'chapman_N_bootstrap_95': [r2(percentile(n_reps, ALPHA / 2)), r2(percentile(n_reps, 1 - ALPHA / 2))],
        'chapman_variance_seber': r2(chapman_var(nA, nB, m)), 'f0_unseen_by_both': r2(n_hat - (nA + nB - m)),
        'n_A_over_N': r4(nA / n_hat) if n_hat else None, 'n_B_over_N': r4(nB / n_hat) if n_hat else None,
        'wording_class': word_class(env[0], env[1]),
    })
    return out


def leave_one_out(per_subject):
    nA = sum(t[0] for t in per_subject)
    nB = sum(t[1] for t in per_subject)
    m = sum(t[2] for t in per_subject)
    if nB == 0:
        return None
    base = m / nB
    worst = 0.0
    for a, b, mm in per_subject:
        if (a, b, mm) == (0, 0, 0):
            continue
        if nB - b == 0:
            continue
        worst = max(worst, abs((m - mm) / (nB - b) - base))
    return r4(worst)


# ---------------------------------------------------------------------------------------------------------------- the analysis


class Data:
    """Everything read from the pinned files, held in memory only."""

    def __init__(self, paths):
        self.paths = paths
        self.stays = {}            # stay -> dict(subject, intime, outtime, careunit)
        for r in rows(paths['icustays']):
            self.stays[int(r['stay_id'])] = {'subject': int(r['subject_id']), 'intime': seconds(r['intime']),
                                             'outtime': seconds(r['outtime']), 'careunit': r['first_careunit']}
        for s in self.stays.values():
            if s['careunit'] not in CAREUNIT_STRATUM:
                raise Stop('UNKNOWN_CAREUNIT')
        self.by_subject = {}
        for sid, s in self.stays.items():
            self.by_subject.setdefault(s['subject'], []).append((s['intime'], s['outtime'], sid))
        for lst in self.by_subject.values():
            lst.sort()
            for (i0, o0, _), (i1, _, _) in zip(lst, lst[1:]):
                if i1 < o0:
                    raise Stop('OVERLAPPING_STAYS')
        self.subjects = sorted(self.by_subject)
        self.subject_index = {s: i for i, s in enumerate(self.subjects)}

    def stay_of(self, subject, t):
        """The ICU stay of this subject containing time t (closed interval), or None."""
        lst = self.by_subject.get(subject)
        if not lst:
            return None
        k = bisect.bisect_right(lst, (t, float('inf'), float('inf'))) - 1
        if k >= 0 and lst[k][0] <= t <= lst[k][1]:
            return lst[k][2]
        return None

    def in_stay(self, stay, t):
        s = self.stays.get(stay)
        return s is not None and s['intime'] <= t <= s['outtime']


def check_lab_mapping(paths):
    """Plan 2.1 mapping check. Returns (dropped {pair: reason}, s4_dropped {pair: reason}); creatinine failing stops."""
    d_items = {int(r['itemid']): r for r in rows(paths['d_items'])}
    d_lab = {int(r['itemid']): r for r in rows(paths['d_labitems'])}
    dropped, s4_dropped = {}, {}

    def lab_ok(itemid, text, fluid):
        r = d_lab.get(itemid)
        if r is None:
            return f'expected labevents {itemid} "{text}" / {fluid}, found no such item'
        if text.lower() not in r['label'].lower() or r['fluid'].strip().lower() != fluid.lower():
            return f'expected labevents {itemid} "{text}" / {fluid}, found "{r["label"]}" / {r["fluid"]}'
        return None

    for pid, analyte, chart_ids, chart_label, lab_ids, text, fluid, _unit, role in L_PAIRS:
        problems = []
        for cid in chart_ids:
            r = d_items.get(cid)
            if r is None or r['label'].strip().lower() != chart_label.lower():
                problems.append(f'expected chartevents {cid} "{chart_label}", found '
                                + ('no such item' if r is None else f'"{r["label"]}"'))
        for lid in lab_ids:
            p = lab_ok(lid, text, fluid)
            if p:
                problems.append(p)
        if problems:
            if role == 'primary':
                raise Stop(f'MAPPING_MISMATCH:{analyte}')
            dropped[pid] = 'mapping mismatch (' + '; '.join(problems) + ')'
    for pid, adds in S4_ADDITIONS.items():
        for lid, text, fluid in adds:
            p = lab_ok(lid, text, fluid)
            if p:
                s4_dropped[pid] = 'mapping mismatch (' + p + ')'
    return dropped, s4_dropped


def drug_itemids(paths):
    """Plan 2.2 (S10): inputevents ids by rule, asserted equal to the table."""
    found = {drug: set() for _, drug, _, _, _ in D_PAIRS}
    for r in rows(paths['d_items']):
        if r['linksto'].strip() != 'inputevents':
            continue
        for _, drug, rx, _, _ in D_PAIRS:
            if re.search(rx, r['label'], re.I):
                found[drug].add(int(r['itemid']))
    for _, drug, _, expected, _ in D_PAIRS:
        if found[drug] != set(expected):
            raise Stop(f'ITEMID_SET_MISMATCH:{drug}')
    return {drug: frozenset(ids) for drug, ids in found.items()}


def per_subject_from_stays(data, stay_counts, stays):
    acc = [[0, 0, 0] for _ in data.subjects]
    for sid in stays:
        c = stay_counts.get(sid)
        if c:
            a = acc[data.subject_index[data.stays[sid]['subject']]]
            a[0] += c[0]
            a[1] += c[1]
            a[2] += c[2]
    return [tuple(a) for a in acc]


def blocks(stay, t):
    return int((t - stay['intime']) // 86400)


def analyse(paths, resamples=None):
    data = Data(paths)
    lab_dropped, s4_dropped = check_lab_mapping(paths)
    ids_by_drug = drug_itemids(paths)
    if resamples is None:
        resamples = draw_resamples(len(data.subjects))
    stays_all = sorted(data.stays)
    hours = {sid: (s['outtime'] - s['intime']) / 3600 for sid, s in data.stays.items()}

    # ---- family L events
    active_L = [p for p in L_PAIRS if p[0] not in lab_dropped]
    chart_item_pair = {cid: p[0] for p in active_L for cid in p[2]}
    lab_item_pair = {lid: p[0] for p in active_L for lid in p[4]}
    s4_item_pair = {lid: pid for pid, adds in S4_ADDITIONS.items() if pid not in s4_dropped and pid not in lab_dropped
                    for lid, _, _ in adds}
    observed = {'chartevents': set(), 'labevents': set(), 'inputevents': set(), 'emar': set()}
    # chart[pid][stay] = {t: (value, unit, valuenum_null)} first in file order; duplicates counted
    chart = {p[0]: {} for p in active_L}
    lab = {p[0]: {} for p in active_L}
    lab_s4 = {pid: {} for pid in S4_ADDITIONS}
    dups = {p[0]: {'A': 0, 'B': 0} for p in active_L}
    for r in rows(paths['chartevents']):
        sid = int(r['stay_id']) if r['stay_id'] else None
        if sid is None:
            continue
        t = seconds(r['charttime'])
        if not data.in_stay(sid, t):
            continue
        observed['chartevents'].add(sid)
        pid = chart_item_pair.get(int(r['itemid']))
        if pid is None:
            continue
        slot = chart[pid].setdefault(sid, {})
        if t in slot:
            dups[pid]['A'] += 1
            continue
        slot[t] = (r['valuenum'], r['valueuom'], r['valuenum'].strip() == '')
    for r in rows(paths['labevents']):
        t = seconds(r['charttime'])
        sid = data.stay_of(int(r['subject_id']), t)
        if sid is None:
            continue
        observed['labevents'].add(sid)
        itemid = int(r['itemid'])
        pid = lab_item_pair.get(itemid)
        rec = (r['valuenum'], r['valueuom'], r['valuenum'].strip() == '')
        if pid is not None:
            slot = lab[pid].setdefault(sid, {})
            if t in slot:
                dups[pid]['B'] += 1
            else:
                slot[t] = rec
        s4pid = s4_item_pair.get(itemid) or (lab_item_pair.get(itemid) if lab_item_pair.get(itemid) in S4_ADDITIONS else None)
        if s4pid is not None and s4pid not in s4_dropped:
            lab_s4[s4pid].setdefault(sid, {}).setdefault(t, rec)   # collapse on (subject, analyte, charttime)

    # ---- family D events
    compiled = [(drug, re.compile(rx, re.I)) for _, drug, rx, _, _ in D_PAIRS]
    item_drug = {i: drug for drug, ids in ids_by_drug.items() for i in ids}
    inp = {drug: {} for drug in ids_by_drug}     # drug -> stay -> list of (start, end, continuous)
    for r in rows(paths['inputevents']):
        sid = int(r['stay_id']) if r['stay_id'] else None
        if sid is None or sid not in data.stays:
            continue
        start, end = seconds(r['starttime']), seconds(r['endtime'])
        if data.in_stay(sid, start):
            observed['inputevents'].add(sid)
        drug = item_drug.get(int(r['itemid']))
        if drug is None:
            continue
        if r['statusdescription'].strip() == 'Rewritten':
            continue
        try:
            amount = float(r['amount'])
        except ValueError:
            continue
        if not amount > 0:
            continue
        inp[drug].setdefault(sid, []).append((start, end, r['ordercategorydescription'].strip() == 'Continuous Med'))
    emar = {drug: {} for drug in ids_by_drug}    # drug -> stay -> list of (t, class)
    med_census = {drug: {'kept': {}, 'route_excluded': {}} for drug in ids_by_drug}
    status_all = {drug: {} for drug in ids_by_drug}
    for r in rows(paths['emar']):
        drug, excluded_drug = drug_of(r['medication'], compiled)
        med = (r['medication'] or '').strip()
        if excluded_drug:
            c = med_census[excluded_drug]['route_excluded']
            c[med] = c.get(med, 0) + 1
        if drug:
            c = med_census[drug]['kept']
            c[med] = c.get(med, 0) + 1
        if not r['charttime']:
            continue
        t = seconds(r['charttime'])
        sid = data.stay_of(int(r['subject_id']), t)
        cls = status_class(r['event_txt'])
        if sid is not None and cls != 'unclassified':
            observed['emar'].add(sid)
        if drug:
            txt = (r['event_txt'] or '').strip()
            sa = status_all[drug].setdefault(txt, {'class': cls, 'rows_all': 0, 'rows_in_analysed_stays': 0})
            sa['rows_all'] += 1
            if sid is not None:
                emar[drug].setdefault(sid, []).append((t, cls, txt))

    # ---- periods
    both_L = observed['chartevents'] & observed['labevents']
    both_D = observed['inputevents'] & observed['emar']
    total_hours = sum(hours.values())
    any_five = {
        'inputevents': {sid for drug in inp for sid, lst in inp[drug].items() if any(data.in_stay(sid, s) for s, _, _ in lst)},
        'emar': {sid for drug in emar for sid, lst in emar[drug].items() if any(c == 'included' for _, c, _ in lst)},
    }
    stratum_of = {sid: CAREUNIT_STRATUM[s['careunit']] for sid, s in data.stays.items()}
    periods = {
        'icu_stays': len(data.stays), 'patients': len(data.subjects),
        'stays_per_stratum': {k: sum(1 for v in stratum_of.values() if v == k) for k in STRATA},
        'stays_left_out_of_S8': sum(1 for v in stratum_of.values() if v is None),
        'observed_by': {src: {'stays': len(obs), 'share_of_stay_hours': r4(sum(hours[s] for s in obs) / total_hours)}
                        for src, obs in sorted(observed.items())},
        'stays_observed_by_both': {'family_L': len(both_L), 'family_D': len(both_D)},
        'share_of_observed_stays_with_an_included_row_for_any_of_the_five_drugs': {
            src: r4(len(any_five[src] & observed[src]) / len(observed[src])) if observed[src] else None for src in any_five},
    }

    def cell(stay_counts, stays):
        ps = per_subject_from_stays(data, stay_counts, stays)
        out = estimate(ps, resamples)
        out['leave_one_subject_out_max_change'] = leave_one_out(ps)
        return out

    def strata_cells(stay_counts, stays):
        out = {}
        for k in STRATA:
            out[k] = cell(stay_counts, [s for s in stays if stratum_of[s] == k])
        sums = [out[k] for k in STRATA]
        out['stratified_chapman_N'] = (r2(sum(chapman(c['n_A'], c['n_B'], c['m']) for c in sums))
                                       if all(c['estimable'] for c in sums) else 'not estimable')
        return out

    # ---- family L counts
    def L_counts(pid, w, stays, include_null=False, interior=None, lab_source=None):
        src_b = lab if lab_source is None else lab_source
        counts = {}
        for sid in stays:
            st = data.stays[sid]
            lo, hi = st['intime'], st['outtime']
            if interior is not None:
                lo, hi = lo + interior * 60, hi - interior * 60

            def times(d):
                return sorted(t for t, (_, _, null) in d.get(sid, {}).items() if (include_null or not null) and lo <= t <= hi)
            a, b = times(chart[pid]), times(src_b[pid])
            if a or b:
                counts[sid] = (len(a), len(b), max_matching(a, b, w * 60))
        return counts

    def L_day_counts(pid, stays):
        counts = {}
        for sid in stays:
            st = data.stays[sid]
            a = {blocks(st, t) for t, (_, _, null) in chart[pid].get(sid, {}).items() if not null}
            b = {blocks(st, t) for t, (_, _, null) in lab[pid].get(sid, {}).items() if not null}
            if a or b:
                counts[sid] = (len(a), len(b), len(a & b))
        return counts

    pairs, sensitivity, not_analysed = {}, {}, []
    for pid, analyte, chart_ids, _cl, lab_ids, _t, _f, unit, role in L_PAIRS:
        if pid in lab_dropped:
            not_analysed.append({'pair': pid, 'concept': analyte, 'reason': lab_dropped[pid]})
            continue
        stays = sorted(both_L)
        res = cell(L_counts(pid, W_PRIMARY, stays), stays)
        # exact-key join (B7) on (stay, analyte, charttime), on the analysed stays
        a_keys = b_keys = exact = agree = agree_den = 0
        units = {'A': {}, 'B': {}}
        for sid in stays:
            ca = {t: v for t, v in chart[pid].get(sid, {}).items() if not v[2]}
            cb = {t: v for t, v in lab[pid].get(sid, {}).items() if not v[2]}
            a_keys += len(ca)
            b_keys += len(cb)
            for side, d in (('A', ca), ('B', cb)):
                for v in d.values():
                    units[side][v[1]] = units[side].get(v[1], 0) + 1
            for t, va in ca.items():
                vb = cb.get(t)
                if vb is None:
                    continue
                exact += 1
                if va[1].strip().lower() == unit.lower() and vb[1].strip().lower() == unit.lower():
                    agree_den += 1
                    if round(float(va[0]), 2) == round(float(vb[0]), 2):
                        agree += 1
        res.update({'family': 'L', 'concept': analyte, 'role': role, 'pair_of_record': role == 'primary',
                    'source_A': 'icu/chartevents', 'source_B': 'hosp/labevents',
                    'chart_itemids': list(chart_ids), 'lab_itemids': list(lab_ids), 'unit_expected': unit,
                    'duplicates_collapsed': dups[pid],
                    'exact_key_share': r4(exact / a_keys) if a_keys else None, 'exact_key_pairs': exact,
                    'value_agreement_share': r4(agree / agree_den) if agree_den else None,
                    'value_agreement_pairs': agree_den,
                    'unit_census': {side: dict(sorted(units[side].items())) for side in units}})
        res['feed_test_met'] = res['exact_key_share'] is not None and res['exact_key_share'] >= FEED_THRESHOLD
        if res['feed_test_met']:
            res['chapman_note'] = 'not an independent-capture estimate (the feed test is met)'
        pairs[pid] = res
        sens = {}
        for w in TOLERANCES:
            sens[f'S1_w{w}'] = cell(L_counts(pid, w, stays), stays)
        sens['S2_interior'] = cell(L_counts(pid, W_PRIMARY, stays, interior=W_PRIMARY), stays)
        sens['S3_valuenum_null_included'] = cell(L_counts(pid, W_PRIMARY, stays, include_null=True), stays)
        if pid in S4_ADDITIONS:
            if pid in s4_dropped:
                sens['S4_one_sided_additions'] = {'not_analysed': s4_dropped[pid]}
            else:
                c = cell(L_counts(pid, W_PRIMARY, stays, lab_source=lab_s4), stays)
                c['note'] = 'one-sided B additions: can only lower p_A'
                sens['S4_one_sided_additions'] = c
        sens['S5_all_stays'] = cell(L_counts(pid, W_PRIMARY, stays_all), stays_all)
        sens['S7_stay_day'] = cell(L_day_counts(pid, stays), stays)
        sens['S8_careunit'] = strata_cells(L_counts(pid, W_PRIMARY, stays), stays)
        sensitivity[pid] = sens

    # ---- family D counts
    def D_counts(drug, stays, mode='point', continuous_only=False):
        counts = {}
        for sid in stays:
            st = data.stays[sid]
            lst = [x for x in inp[drug].get(sid, []) if (x[2] or not continuous_only)]
            if mode == 'overlap':
                a = any(s <= st['outtime'] and e >= st['intime'] for s, e, _ in lst)
            else:
                a = any(st['intime'] <= s <= st['outtime'] for s, _, _ in lst)
            b = any(c == 'included' for _, c, _ in emar[drug].get(sid, []))
            if a or b:
                counts[sid] = (int(a), int(b), int(a and b))
        return counts

    def D_day_counts(drug, stays):
        counts = {}
        for sid in stays:
            st = data.stays[sid]
            a = {blocks(st, s) for s, _, _ in inp[drug].get(sid, []) if st['intime'] <= s <= st['outtime']}
            b = {blocks(st, t) for t, c, _ in emar[drug].get(sid, []) if c == 'included'}
            if a or b:
                counts[sid] = (len(a), len(b), len(a & b))
        return counts

    for pid, drug, rx, ids, role in D_PAIRS:
        stays = sorted(both_D)
        rows_in = [(c, txt) for sid in stays for _, c, txt in emar[drug].get(sid, [])]
        for c, txt in rows_in:
            status_all[drug][txt]['rows_in_analysed_stays'] += 1
        unclassified = sum(1 for c, _ in rows_in if c == 'unclassified')
        unclean = sorted(s for s in med_census[drug]['kept'] if drug in CLEANLINESS_DRUGS and not clean_string(s))
        base = {'family': 'D', 'concept': drug, 'role': role, 'pair_of_record': role == 'primary',
                'source_A': 'icu/inputevents', 'source_B': 'hosp/emar', 'inputevents_itemids': sorted(ids_by_drug[drug]),
                'emar_rows_in_analysed_stays': len(rows_in), 'emar_unclassified_rows_in_analysed_stays': unclassified}
        if unclean:
            not_analysed.append({'pair': pid, 'concept': drug, 'reason': 'route ambiguity (strings not clean)',
                                 'unclean_strings': unclean})
            continue
        if rows_in and unclassified / len(rows_in) > UNCLASSIFIED_MAX_SHARE:
            res = dict(base, estimable=False, wording_class='not estimable',
                       not_estimable_reasons=['unclassified emar statuses (> 1% of the drug\'s rows in the analysed stays)'])
            ps = per_subject_from_stays(data, D_counts(drug, stays), stays)
            res.update({'n_A': sum(t[0] for t in ps), 'n_B': sum(t[1] for t in ps), 'm': sum(t[2] for t in ps)})
            pairs[pid] = res
            continue
        res = cell(D_counts(drug, stays), stays)
        res.update(base)
        pairs[pid] = res
        sens = {
            'S5_all_stays': cell(D_counts(drug, stays_all), stays_all),
            'S6_continuous_only': cell(D_counts(drug, stays, continuous_only=True), stays),
            'S7_stay_day': cell(D_day_counts(drug, stays), stays),
            'S7b_A_interval_overlap': dict(cell(D_counts(drug, stays, mode='overlap'), stays),
                                           note='asymmetric in A\'s favour'),
            'S8_careunit': strata_cells(D_counts(drug, stays), stays),
        }
        sensitivity[pid] = sens

    for pid, res in pairs.items():
        moved = []
        for name, c in sorted(sensitivity.get(pid, {}).items()):
            cells = [(name, c)] if 'wording_class' in c else [(f'{name}/{k}', v) for k, v in c.items() if isinstance(v, dict)]
            for nm, cc in cells:
                if cc.get('estimable') and cc.get('wording_class') != res.get('wording_class'):
                    moved.append({'cell': nm, 'wording_class': cc['wording_class']})
        res['sensitivity_cells_with_another_class'] = moved

    medication_census = {d: {k: dict(sorted(v.items())) for k, v in c.items()} for d, c in sorted(med_census.items())}
    status_census = {d: dict(sorted(c.items())) for d, c in sorted(status_all.items())}
    for drug in NOT_ANALYSED_DRUGS:
        not_analysed.append({'concept': drug, 'reason': NOT_ANALYSED_DRUGS[drug]})
    return {'periods': periods, 'pairs': pairs, 'sensitivity': sensitivity, 'medication_census': medication_census,
            'emar_status_census': status_census, 'not_analysed': not_analysed}


# ---------------------------------------------------------------------------------------------------------------- the report


def parameters():
    return {
        'plan': 'W9 analysis plan v2.1 (frozen 2026-12-28)',
        'tolerance_primary_minutes': W_PRIMARY, 'S1_tolerances_minutes': list(TOLERANCES),
        'units': {'family_L': 'one result: (stay, analyte, charttime), duplicates collapsed',
                  'family_D': 'one (stay, drug) exposure, point-in-stay on both sides (A by starttime, B by charttime)'},
        'matching': 'm = maximum one-to-one matching within the tolerance (two-pointer); exact-time share and value agreement on '
                    'an exact-key join on (stay, analyte, charttime); value agreement compares values rounded to 2 decimals '
                    'where both units equal the expected unit (compared case-insensitively)',
        'observed_by': 'a stay is observed by a source with >= 1 row inside [intime, outtime] (emar: included or excluded '
                       'status only); primary analyses condition on stays observed by both sources',
        'classified_quantity': 'p_A = m / n_B (both families); p_B reported without a class',
        'classifying_interval': 'the envelope: min of the bootstrap and Clopper-Pearson lower bounds, max of their upper bounds',
        'wording_classes': {'recorded nearly all': f'envelope lower >= {NEAR_ALL}',
                            'recorded well below all': f'envelope upper < {WELL_BELOW}',
                            'inconclusive at this sample size': 'otherwise'},
        'intervals_are': 'per pair and per cell, 95%, not simultaneous',
        'pairs_of_record': ['L1 creatinine', 'D1 norepinephrine'],
        'bootstrap': {'seed': SEED, 'replicates': REPLICATES, 'cluster': 'patient (sorted subject list)',
                      'draws': 'drawn once with random.Random(seed).randrange(n), shared by every pair and cell',
                      'interval': 'percentile, linear interpolation between order statistics'},
        'python_version': platform.python_version(),
        'estimability_floor': dict(FLOOR, note='m >= 7 is Robson and Regier\'s floor for Lincoln-Petersen and Chapman; for '
                                               'the conditional p it is a convention'),
        'feed_test': f'exact-key share >= {FEED_THRESHOLD} (read on L1)',
        'lab_pairs': [{'pair': p[0], 'analyte': p[1], 'chart_itemids': list(p[2]), 'chart_label': p[3], 'lab_itemids': list(p[4]),
                       'lab_label_text': p[5], 'fluid': p[6], 'unit': p[7], 'role': p[8]} for p in L_PAIRS],
        'S4_one_sided_additions': {k: [list(a) for a in v] for k, v in S4_ADDITIONS.items()},
        'drug_pairs': [{'pair': p[0], 'drug': p[1], 'regex_case_insensitive': p[2], 'inputevents_itemids': list(p[3]),
                        'role': p[4]} for p in D_PAIRS],
        'drug_itemids_rule': 'every d_items row with linksto = inputevents whose label matches the drug regex; asserted equal',
        'inputevents_filters': 'statusdescription != Rewritten and amount > 0; S6 keeps ordercategorydescription = Continuous Med',
        'route_exclusion_case_insensitive': ROUTE_EXCLUSION,
        'cleanliness_rule': {'drugs': list(CLEANLINESS_DRUGS), 'generic_fullmatch_case_insensitive': CLEAN_GENERIC,
                             'iv_markers_search_case_insensitive': IV_MARKERS,
                             'rule': 'every kept matched string is the generic name or carries an IV marker; otherwise the '
                                     'pair is not analysed'},
        'emar_status_rule': {'match': 'trimmed, case-sensitive full match',
                             'included_pattern': STATUS_INCLUDED, 'included_exact': list(STATUS_INCLUDED_EXACT),
                             'excluded_pattern': STATUS_EXCLUDED, 'excluded_exact': list(STATUS_EXCLUDED_EXACT),
                             'unclassified': 'anything else',
                             'unclassified_max_share': UNCLASSIFIED_MAX_SHARE,
                             'unclassified_denominator': 'the drug\'s emar rows (kept after the route exclusion) inside the '
                                                         'analysed ICU stays, any status'},
        'careunit_strata': CAREUNIT_STRATUM,
        'sensitivity_list': {'S1': 'tolerance 0, 15, 240 min (L)', 'S2': 'interior period (L only)',
                             'S3': 'valuenum null included (L)', 'S4': 'one-sided B additions (L4, L7)',
                             'S5': 'all ICU stays', 'S6': 'inputevents Continuous Med only (D)',
                             'S7': 'stay-day grain, point-in-block on both sides',
                             'S7b': 'A on interval overlap with the stay, B unchanged (D; asymmetric in A\'s favour)',
                             'S8': 'stratified by first_careunit', 'S9': 'leave-one-subject-out maximum change of p_A'},
    }


def fmt_iv(iv):
    return f'{iv[0]:.4f} to {iv[1]:.4f}'


def wording(result):
    p = result['pairs']
    out = []
    l1 = p.get('L1')
    if l1 and l1.get('estimable'):
        out.append(f"In the open MIMIC-IV demo 2.2 ({result['periods']['patients']} patients, {result['periods']['icu_stays']} ICU "
                   f"stays), within the ICU stays that both sources observe, chartevents recorded {l1['m']} of the {l1['n_B']} "
                   f"creatinine results that labevents holds (p = {l1['p_A']:.4f}; patient-bootstrap 95% interval "
                   f"{fmt_iv(l1['p_A_bootstrap_95'])}; exact 95% interval {fmt_iv(l1['p_A_clopper_pearson_95'])}): "
                   f"\"{l1['wording_class']}\".")
        share = l1['exact_key_share']
        if l1['feed_test_met']:
            out.append(f"The two sources are not independent: the exact-key share is {100 * share:.1f}%, which is consistent with "
                       "chartevents' laboratory items being a feed from the same laboratory system. So this measures transfer into "
                       "the ICU record, not the completeness of either source against what happened.")
        else:
            out.append(f"The two sources agree exactly on time for {100 * (share or 0):.1f}% of chartevents' results; their "
                       "dependence is not established, so the Chapman figures are shown with the independence caveat.")
    elif l1:
        out.append(f"Creatinine: not estimable ({'; '.join(l1['not_estimable_reasons'])}).")
    d1 = p.get('D1')
    if d1 and d1.get('estimable'):
        out.append(f"Norepinephrine: inputevents recorded {d1['m']} of the {d1['n_B']} ICU stays in which emar records an "
                   f"administration (p = {d1['p_A']:.4f}; patient-bootstrap 95% interval {fmt_iv(d1['p_A_bootstrap_95'])}; exact "
                   f"95% interval {fmt_iv(d1['p_A_clopper_pearson_95'])}): \"{d1['wording_class']}\".")
    elif d1:
        out.append(f"Norepinephrine: not estimable ({'; '.join(d1.get('not_estimable_reasons', []))}).")
    else:
        out.append('Norepinephrine: not analysed.')
    if any(v.get('family') == 'D' and v.get('wording_class') == 'recorded well below all' for v in p.values()):
        out.append('This can reflect which system the ICU documents infusions in, not a failure to record.')
    out.append('All intervals are per pair and not simultaneous. This is evidence from one public sample. It changes no rule, '
               'answer or served result. The coverage rule stays parked under the owner\'s 2026-12-13 ruling, and whether this '
               'evidence bears on its reopen condition is the owner\'s decision.')
    return out


DISCLOSURES = [
    'Two sources only: independence cannot be tested. For family L the feed test reports whether the sources are copies; for '
    'family D the direction of dependence is unknown (positive dependence makes p an upper bound, negative a lower bound).',
    'Heterogeneity of capture (by patient, unit, stay length) biases two-source estimates even with independent lists; only S8 '
    'and S9 address it.',
    'Partial observation inside a stay is not modelled: a stay is observed or not.',
    'A low p_A for drugs can reflect which system the ICU documents in, not an omission.',
    'The 100 demo patients are not the MIMIC-IV population; no external validity is claimed.',
    'labevents is read for agreement counts only, never ingested as claims (issue C1).',
    'Aggregate counts only: no subject, admission or stay ids, timestamps, per-patient values or local paths.',
    'Stays Neuro Intermediate and Neuro Stepdown (not ICUs) are left out of S8 only.',
]


def artifacts(root=ROOT):
    return {f: hashlib.sha256((root / f).read_bytes()).hexdigest() for f in (THIS, PIN)}


def result_digest(report):
    body = {k: v for k, v in report.items() if k not in ('artifacts', 'result_sha256')}
    return hashlib.sha256(json.dumps(body, sort_keys=True).encode()).hexdigest()


def build_report(paths, inputs, resamples=None):
    result = analyse(paths, resamples)
    report = {
        'profile': PROFILE, 'dataset_id': 'mimic-iv-demo-2.2',
        'question': 'Within a period that a source observes, does the source record what happens in it? Estimated capture per '
                    'concept and source by two-source agreement on the open MIMIC-IV demo 2.2; evidence only.',
        'inputs': inputs, 'parameters': parameters(), 'disclosures': DISCLOSURES, **result,
    }
    report['wording'] = wording(report)
    report['artifacts'] = artifacts()
    report['result_sha256'] = result_digest(report)
    return report


def dumps(report):
    return json.dumps(report, sort_keys=True, indent=1) + '\n'


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--icu-dir', required=True)
    ap.add_argument('--hosp-dir', required=True)
    ap.add_argument('--pin', default=str(ROOT / PIN))
    ap.add_argument('--output', default=str(ROOT / REPORT))
    args = ap.parse_args(argv)
    try:
        pin = json.loads(Path(args.pin).read_text(encoding='utf-8'))
        paths, inputs = locate(pin, args.icu_dir, args.hosp_dir)
        report = build_report(paths, inputs)
    except Stop as e:
        print(f'STOP {e}', file=sys.stderr)
        return 2
    Path(args.output).write_text(dumps(report), encoding='utf-8')
    print(f'wrote {args.output} ({PROFILE}): ' + ' | '.join(report['wording']))
    return 0


if __name__ == '__main__':
    sys.exit(main())
