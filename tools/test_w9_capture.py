"""W9's capture tool (`tools/w9_capture.py`): matching, the exact-key join, Chapman and Clopper-Pearson, the classifying envelope,
periods and observation, the emar status rule, the phenylephrine route and cleanliness rules, item ids by rule, inputevents
filters and units, the symmetric whole-blood pairs and one-sided S4, the careunit table, mapping drops and stops, the floor,
determinism, the pin and repository guards, no repository imports, and the committed report's binding.

Synthetic gz fixtures only (written to a temporary directory); nothing here reads the demo. Test 18 duplicates the provenance
gate for the committed report: it fails on any edit to the tool or the pin until the report is regenerated, by design."""
import ast
import csv
import gzip
import hashlib
import json
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / 'tools') not in sys.path:
    sys.path.insert(0, str(ROOT / 'tools'))

import w9_capture as w9  # noqa: E402

T0 = '2150-01-01 00:00:00'


def ts(minutes):
    import datetime
    return (datetime.datetime(2150, 1, 1) + datetime.timedelta(minutes=minutes)).strftime('%Y-%m-%d %H:%M:%S')


def write(path, header, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    with gzip.open(path, 'wt', newline='', encoding='utf-8') as h:
        w = csv.writer(h)
        w.writerow(header)
        w.writerows(rows)


D_ITEMS_HDR = ['itemid', 'label', 'abbreviation', 'linksto', 'category', 'unitname', 'param_type', 'lownormalvalue', 'highnormalvalue']
LAB_LABELS = {50912: ('Creatinine', 'Blood'), 50971: ('Potassium', 'Blood'), 50983: ('Sodium', 'Blood'),
              51222: ('Hemoglobin', 'Blood'), 51006: ('Urea Nitrogen', 'Blood'), 51265: ('Platelet Count', 'Blood'),
              51301: ('White Blood Cells', 'Blood'), 50813: ('Lactate', 'Blood'), 50822: ('Potassium, Whole Blood', 'Blood'),
              50824: ('Sodium, Whole Blood', 'Blood'), 50811: ('Hemoglobin', 'Blood'), 51300: ('WBC Count', 'Blood')}
DRUG_LABELS = {221906: 'Norepinephrine', 221749: 'Phenylephrine', 229630: 'Phenylephrine (50/250)', 229631: 'Phenylephrine (200/250)',
               229632: 'Phenylephrine (Intubation)', 222168: 'Propofol', 222315: 'Vasopressin', 225150: 'Dexmedetomidine (Precedex)',
               229420: 'Dexmedetomidine (Precedex)', 221289: 'Epinephrine'}


class Fixture:
    """A small synthetic demo. `stays`: (subject, stay, in_min, out_min, careunit)."""

    def __init__(self, tmp, stays=None, chart=(), lab=(), inputs=(), emar=(), d_items_extra=(), lab_labels=None,
                 drop_chart_label=None):
        self.icu, self.hosp = Path(tmp) / 'icu', Path(tmp) / 'hosp'
        stays = stays or [(s, 1000 + s, 0, 72 * 60, 'Medical Intensive Care Unit (MICU)') for s in range(1, 21)]
        write(self.icu / 'icustays.csv.gz', ['subject_id', 'hadm_id', 'stay_id', 'first_careunit', 'last_careunit', 'intime',
                                            'outtime', 'los'],
              [(s, 500 + s, st, cu, cu, ts(i), ts(o), (o - i) / 1440) for s, st, i, o, cu in stays])
        di = [(p[2][0], p[3], p[3], 'chartevents', 'Labs', '', 'Numeric', '', '') for p in w9.L_PAIRS
              if p[2][0] != drop_chart_label]
        di += [(i, lbl, lbl, 'inputevents', 'Medications', 'mg', 'Solution', '', '') for i, lbl in DRUG_LABELS.items()]
        di += list(d_items_extra)
        write(self.icu / 'd_items.csv.gz', D_ITEMS_HDR, di)
        # chart: (subject, stay, itemid, minute, value, unit)
        write(self.icu / 'chartevents.csv.gz', ['subject_id', 'hadm_id', 'stay_id', 'caregiver_id', 'charttime', 'storetime',
                                               'itemid', 'value', 'valuenum', 'valueuom', 'warning'],
              [(s, 0, st, 0, ts(t), ts(t), it, v, v, u, 0) for s, st, it, t, v, u in chart])
        # inputs: (subject, stay, itemid, start, end, amount, category, status)
        write(self.icu / 'inputevents.csv.gz', ['subject_id', 'hadm_id', 'stay_id', 'caregiver_id', 'starttime', 'endtime', 'storetime',
                                               'itemid', 'amount', 'amountuom', 'rate', 'rateuom', 'orderid', 'linkorderid',
                                               'ordercategoryname', 'secondaryordercategoryname', 'ordercomponenttypedescription',
                                               'ordercategorydescription', 'patientweight', 'totalamount', 'totalamountuom',
                                               'isopenbag', 'continueinnextdept', 'statusdescription', 'originalamount',
                                               'originalrate'],
              [(s, 0, st, 0, ts(a), ts(b), ts(a), it, amt, 'mg', '', '', 1, 1, '', '', '', cat, 70, '', '', 0, 0, status, amt, '')
               for s, st, it, a, b, amt, cat, status in inputs])
        labels = LAB_LABELS if lab_labels is None else lab_labels
        write(self.hosp / 'd_labitems.csv.gz', ['itemid', 'label', 'fluid', 'category'],
              [(i, lbl, fl, 'Chemistry') for i, (lbl, fl) in labels.items()])
        # lab: (subject, itemid, minute, value, unit)
        write(self.hosp / 'labevents.csv.gz', ['labevent_id', 'subject_id', 'hadm_id', 'specimen_id', 'itemid', 'order_provider_id',
                                              'charttime', 'storetime', 'value', 'valuenum', 'valueuom', 'ref_range_lower',
                                              'ref_range_upper', 'flag', 'priority', 'comments'],
              [(k, s, '', k, it, '', ts(t), ts(t), v, v, u, '', '', '', '', '') for k, (s, it, t, v, u) in enumerate(lab)])
        # emar: (subject, minute, medication, event_txt)
        write(self.hosp / 'emar.csv.gz', ['subject_id', 'hadm_id', 'emar_id', 'emar_seq', 'poe_id', 'pharmacy_id', 'enter_provider_id',
                                         'charttime', 'medication', 'event_txt', 'scheduletime', 'storetime'],
              [(s, 0, k, k, '', '', '', ts(t), med, ev, ts(t), ts(t)) for k, (s, t, med, ev) in enumerate(emar)])
        write(self.hosp / 'admissions.csv.gz', ['subject_id', 'hadm_id', 'admittime', 'dischtime'],
              [(s, 500 + s, ts(-600), ts(5000)) for s, _, _, _, _ in stays])
        self.paths = {}
        files = {}
        for d, names in ((self.icu, ('icustays', 'chartevents', 'd_items', 'inputevents')),
                         (self.hosp, ('labevents', 'd_labitems', 'emar', 'admissions'))):
            for n in names:
                p = d / f'{n}.csv.gz'
                self.paths[n] = p
                files[n] = {'released_path': f'{d.name}/{n}.csv.gz', 'file_sha256': w9.sha256_file(p),
                            'rows': w9.count_records(p)}
        self.pin = {'files': files}


def rich(tmp, **kw):
    """Twenty subjects, one stay each: creatinine charted and in the lab on the same minute (plus one lab-only result per
    subject), and norepinephrine in both inputevents and emar for every stay; emar observes every stay."""
    chart, lab, inputs, emar = [], [], [], []
    for s in range(1, 21):
        st = 1000 + s
        chart.append((s, st, 220615, 60, '1.1', 'mg/dL'))
        lab.append((s, 50912, 60, '1.1', 'mg/dL'))
        lab.append((s, 50912, 600, '1.3', 'mg/dL'))
        inputs.append((s, st, 221906, 120, 240, 1, 'Continuous Med', 'FinishedRunning'))
        emar.append((s, 130, 'Norepinephrine', 'Started'))
    return Fixture(tmp, chart=kw.pop('chart', chart), lab=kw.pop('lab', lab), inputs=kw.pop('inputs', inputs),
                   emar=kw.pop('emar', emar), **kw)


class Matching(unittest.TestCase):
    def test_1_maximum_one_to_one(self):
        self.assertEqual(w9.max_matching([0, 59], [-59, 0], 60), 2)        # B7: "exact first, then greedy" gives 1
        self.assertEqual(w9.max_matching([0, 100], [50], 60), 1)            # chain a-b-a: one partner only
        self.assertEqual(w9.max_matching([0, 100, 200], [50, 150], 60), 2)
        self.assertEqual(w9.max_matching([], [1], 60), 0)
        self.assertEqual(w9.max_matching([0], [61], 60), 0)

    def test_2_exact_key_join_not_greedy_partner(self):
        with tempfile.TemporaryDirectory() as tmp:
            chart = [(s, 1000 + s, 220615, 60, '1.1', 'mg/dL') for s in range(1, 21)]
            lab = [(s, 50912, 30, '9.9', 'mg/dL') for s in range(1, 21)] + [(s, 50912, 60, '1.1', 'mg/dL') for s in range(1, 21)]
            f = rich(tmp, chart=chart, lab=lab)
            r = w9.analyse(f.paths, w9.draw_resamples(20, replicates=50))['pairs']['L1']
            self.assertEqual(r['exact_key_share'], 1.0)        # greedy would pair 60 with 30
            self.assertEqual(r['value_agreement_share'], 1.0)
            self.assertEqual(r['m'], 20)


class Statistics(unittest.TestCase):
    def test_3_chapman_and_shares(self):
        self.assertAlmostEqual(w9.chapman(10, 20, 5), 11 * 21 / 6 - 1)
        self.assertAlmostEqual(w9.chapman(3, 4, 0), 4 * 5 - 1)
        res = w9.estimate([(10, 20, 8)] * 5, w9.draw_resamples(5, replicates=20))
        self.assertEqual((res['n_A'], res['n_B'], res['m']), (50, 100, 40))
        self.assertEqual(res['p_A'], 0.4)
        self.assertEqual(res['p_B'], 0.8)
        self.assertAlmostEqual(res['f0_unseen_by_both'], round(w9.chapman(50, 100, 40) - 110, 2))

    def test_4_clopper_pearson(self):
        self.assertEqual(w9.clopper_pearson(0, 10)[0], 0.0)
        self.assertAlmostEqual(w9.clopper_pearson(0, 10)[1], 0.3085, places=4)
        lo, hi = w9.clopper_pearson(5, 10)
        self.assertAlmostEqual(lo, 0.1871, places=4)
        self.assertAlmostEqual(hi, 0.8129, places=4)
        self.assertAlmostEqual(w9.clopper_pearson(10, 10)[0], 0.025 ** 0.1, places=6)
        self.assertAlmostEqual(w9.clopper_pearson(30, 30)[0], 0.8843, places=4)

    def test_5_envelope_with_m_equal_n_B(self):
        res = w9.estimate([(3, 3, 3)] * 10, w9.draw_resamples(10, replicates=200))
        self.assertEqual(res['p_A_bootstrap_95'], [1.0, 1.0])
        self.assertEqual(res['p_A_classifying_envelope_95'][0], res['p_A_clopper_pearson_95'][0])
        self.assertEqual(res['wording_class'], 'inconclusive at this sample size')
        self.assertEqual(w9.word_class(0.96, 1.0), 'recorded nearly all')
        self.assertEqual(w9.word_class(0.5, 0.89), 'recorded well below all')

    def test_14_floor(self):
        rs = w9.draw_resamples(10, replicates=20)
        self.assertIn('m < 7', w9.estimate([(1, 1, 0)] * 9 + [(6, 6, 6)], rs)['not_estimable_reasons'])
        self.assertIn('n_A < 10', w9.estimate([(1, 2, 1)] * 8 + [(0, 0, 0)] * 2, rs)['not_estimable_reasons'])
        self.assertIn('n_B < 10', w9.estimate([(2, 1, 1)] * 8 + [(0, 0, 0)] * 2, rs)['not_estimable_reasons'])
        r = w9.estimate([(10, 10, 10)] * 2 + [(0, 0, 0)] * 8, rs)
        self.assertIn('matched units from < 5 patients', r['not_estimable_reasons'])
        self.assertTrue(any('unstable' in x for x in r['not_estimable_reasons']))
        self.assertEqual(r['wording_class'], 'not estimable')
        self.assertNotIn('p_A', r)


class Rules(unittest.TestCase):
    def test_6_periods_and_observation(self):
        with tempfile.TemporaryDirectory() as tmp:
            emar = [(s, 130, 'Norepinephrine', 'Started') for s in range(1, 19)]
            emar += [(19, 130, 'Norepinephrine', 'Mystery'), (20, 99999, 'Norepinephrine', 'Started')]   # unclassified; outside
            f = rich(tmp, emar=emar)
            out = w9.analyse(f.paths, w9.draw_resamples(20, replicates=20))
            self.assertEqual(out['periods']['observed_by']['emar']['stays'], 18)
            self.assertEqual(out['periods']['stays_observed_by_both']['family_D'], 18)
        with tempfile.TemporaryDirectory() as tmp:
            stays = [(1, 1001, 0, 600, 'Medical Intensive Care Unit (MICU)'), (1, 1002, 300, 900, 'Medical Intensive Care Unit (MICU)')]
            f = Fixture(tmp, stays=stays)
            with self.assertRaisesRegex(w9.Stop, 'OVERLAPPING_STAYS'):
                w9.analyse(f.paths)

    def test_7_status_rule(self):
        for t in ('Administered', 'Started', 'Restarted in Other Location', 'Delayed Rate Change', 'New Bag',
                  'Bolus from IV Drip', 'Delayed Partial Administered', 'Documented in O.R. Holding', ' Administered '):
            self.assertEqual(w9.status_class(t), 'included', t)
        for t in ('Not Given', 'Delayed Not Given', 'Hold Dose', 'Stopped', 'Stopped in Other Location', 'Confirmed', 'Flushed',
                  'Infusion Reconciliation', 'Assessed', 'Delayed'):
            self.assertEqual(w9.status_class(t), 'excluded', t)
        for t in ('administered', 'Mystery', '', None, 'Applied in Other Location'):
            self.assertEqual(w9.status_class(t), 'unclassified', t)
        with tempfile.TemporaryDirectory() as tmp:   # 2 unclassified of 40 rows (5%) > 1%: not estimable
            emar = [(s, 130, 'Norepinephrine', 'Started') for s in range(1, 21)]
            emar += [(s, 140, 'Norepinephrine', 'Confirmed') for s in range(1, 19)]
            emar += [(19, 150, 'Norepinephrine', 'Mystery'), (20, 150, 'Norepinephrine', 'Mystery')]
            r = w9.analyse(rich(tmp, emar=emar).paths, w9.draw_resamples(20, replicates=20))['pairs']['D1']
            self.assertFalse(r['estimable'])
            self.assertEqual(r['emar_rows_in_analysed_stays'], 40)
            self.assertIn('unclassified', r['not_estimable_reasons'][0])

    def test_8_route_and_cleanliness(self):
        comp = [(d, __import__('re').compile(rx, 2)) for _, d, rx, _, _ in w9.D_PAIRS]
        self.assertEqual(w9.drug_of('Phenylephrine 2.5% Ophth Soln', comp), (None, 'phenylephrine'))
        self.assertEqual(w9.drug_of('Phenylephrine 0.25% Nasal Spray', comp), (None, 'phenylephrine'))
        self.assertEqual(w9.drug_of('Propofol 1%', comp), ('propofol', None))
        self.assertEqual(w9.drug_of('Phenylephrine gtt', comp), ('phenylephrine', None))
        self.assertTrue(w9.clean_string('Phenylephrine'))
        self.assertTrue(w9.clean_string('PHENYLEPHRINE HCL'))
        self.assertTrue(w9.clean_string('Phenylephrine HCl 10 mg/mL Vial'))
        self.assertTrue(w9.clean_string('Phenylephrine in NS'))
        self.assertFalse(w9.clean_string('Phenylephrine tablet'))
        with tempfile.TemporaryDirectory() as tmp:
            emar = [(s, 130, 'Norepinephrine', 'Started') for s in range(1, 21)] + [(1, 140, 'Phenylephrine tablet', 'Administered')]
            out = w9.analyse(rich(tmp, emar=emar).paths, w9.draw_resamples(20, replicates=20))
            self.assertNotIn('D2', out['pairs'])
            self.assertTrue(any(x.get('pair') == 'D2' and 'not clean' in x['reason'] for x in out['not_analysed']))
            self.assertEqual(out['medication_census']['phenylephrine']['kept'], {'Phenylephrine tablet': 1})

    def test_9_itemids_by_rule(self):
        with tempfile.TemporaryDirectory() as tmp:
            f = rich(tmp, d_items_extra=[(299999, 'Propofol (Intubation)', '', 'inputevents', 'Medications', '', '', '', '')])
            with self.assertRaisesRegex(w9.Stop, 'ITEMID_SET_MISMATCH:propofol'):
                w9.analyse(f.paths)

    def test_10_inputevents_filters_and_units(self):
        with tempfile.TemporaryDirectory() as tmp:
            inputs = [(s, 1000 + s, 221906, 120, 240, 1, 'Continuous Med', 'FinishedRunning') for s in range(1, 11)]
            inputs += [(s, 1000 + s, 221906, 120, 240, 1, 'Continuous Med', 'Rewritten') for s in range(11, 14)]
            inputs += [(s, 1000 + s, 221906, 120, 240, 0, 'Continuous Med', 'FinishedRunning') for s in range(14, 17)]
            inputs += [(s, 1000 + s, 221906, -120, 240, 1, 'Continuous Med', 'FinishedRunning') for s in range(17, 21)]  # before intime
            inputs += [(s, 1000 + s, 222168, 60, 61, 1, 'Drug Push', 'FinishedRunning') for s in range(1, 21)]
            out = w9.analyse(rich(tmp, inputs=inputs).paths, w9.draw_resamples(20, replicates=20))
            d1 = out['pairs']['D1']
            self.assertEqual((d1['n_A'], d1['n_B'], d1['m']), (10, 20, 10))                    # point-in-stay; filters
            s7b = out['sensitivity']['D1']['S7b_A_interval_overlap']
            self.assertEqual(s7b['n_A'], 14)                                                  # overlap counts the 4 early ones
            self.assertEqual(out['sensitivity']['D1']['S7_stay_day']['n_A'], 10)
            self.assertEqual(out['sensitivity']['D3']['S6_continuous_only']['n_A'], 0)

    def test_11_whole_blood_pairs_and_s4(self):
        with tempfile.TemporaryDirectory() as tmp:
            chart = [(s, 1000 + s, 227464, 60, '4.0', 'mEq/L') for s in range(1, 21)]
            chart += [(s, 1000 + s, 220228, 60, '9.0', 'g/dl') for s in range(1, 21)]
            lab = [(s, 50822, 60, '4.0', 'mEq/L') for s in range(1, 21)] + [(s, 50971, 60, '4.1', 'mEq/L') for s in range(1, 21)]
            lab += [(s, 51222, 60, '9.0', 'g/dL') for s in range(1, 21)] + [(s, 50811, 60, '9.1', 'g/dL') for s in range(1, 21)]
            lab += [(s, 50811, 300, '9.1', 'g/dL') for s in range(1, 21)]
            out = w9.analyse(rich(tmp, chart=chart, lab=lab).paths, w9.draw_resamples(20, replicates=20))
            self.assertEqual((out['pairs']['L9']['n_A'], out['pairs']['L9']['m']), (20, 20))
            self.assertEqual(out['pairs']['L2']['n_A'], 0)                       # whole-blood chart never matches serum K
            self.assertEqual(out['pairs']['L4']['value_agreement_share'], 1.0)   # unit compared case-insensitively
            s4 = out['sensitivity']['L4']['S4_one_sided_additions']
            self.assertEqual(s4['n_B'], 40)                                      # 51222 and 50811 at 60 collapse; 50811 at 300
            self.assertIn('can only lower', s4['note'])

    def test_12_careunits(self):
        with tempfile.TemporaryDirectory() as tmp:
            f = Fixture(tmp, stays=[(1, 1001, 0, 600, 'Moon Unit')])
            with self.assertRaisesRegex(w9.Stop, 'UNKNOWN_CAREUNIT'):
                w9.analyse(f.paths)
        with tempfile.TemporaryDirectory() as tmp:
            stays = [(s, 1000 + s, 0, 4320, 'Medical Intensive Care Unit (MICU)') for s in range(1, 19)]
            stays += [(19, 1019, 0, 4320, 'Neuro Stepdown'), (20, 1020, 0, 4320, 'Neuro Intermediate')]
            out = w9.analyse(rich(tmp, stays=stays).paths, w9.draw_resamples(20, replicates=20))
            self.assertEqual(out['periods']['stays_left_out_of_S8'], 2)
            self.assertEqual(out['sensitivity']['L1']['S8_careunit']['medical']['n_A'], 18)

    def test_13_mapping_drop_and_stop(self):
        with tempfile.TemporaryDirectory() as tmp:
            labels = dict(LAB_LABELS)
            labels[50813] = ('Lactate Dehydrogenase', 'Ascites')
            out = w9.analyse(rich(tmp, lab_labels=labels).paths, w9.draw_resamples(20, replicates=20))
            self.assertNotIn('L8', out['pairs'])
            self.assertTrue(any(x.get('pair') == 'L8' and 'mapping mismatch' in x['reason'] for x in out['not_analysed']))
        with tempfile.TemporaryDirectory() as tmp:
            labels = dict(LAB_LABELS)
            labels[50912] = ('Creatinine, Urine', 'Urine')
            with self.assertRaisesRegex(w9.Stop, 'MAPPING_MISMATCH:creatinine'):
                w9.analyse(rich(tmp, lab_labels=labels).paths)


class Report(unittest.TestCase):
    def test_15_determinism(self):
        rs = w9.draw_resamples(20, replicates=30)
        self.assertEqual(rs, w9.draw_resamples(20, replicates=30))
        with tempfile.TemporaryDirectory() as tmp:
            f = rich(tmp)
            paths, inputs = w9.locate(f.pin, f.icu, f.hosp)
            a = w9.dumps(w9.build_report(paths, inputs))
            b = w9.dumps(w9.build_report(paths, inputs))
            self.assertEqual(a, b)
            rep = json.loads(a)
            self.assertEqual(rep['pairs']['L1']['m'], 20)
            self.assertEqual(rep['pairs']['L1']['n_B'], 40)
            self.assertTrue(rep['pairs']['L1']['feed_test_met'])

    def test_16_pin_and_repository_guards(self):
        with tempfile.TemporaryDirectory() as tmp:
            f = rich(tmp)
            bad = json.loads(json.dumps(f.pin))
            bad['files']['emar']['rows'] += 1
            with self.assertRaisesRegex(w9.Stop, 'PIN_MISMATCH:emar'):
                w9.locate(bad, f.icu, f.hosp)
            bad = json.loads(json.dumps(f.pin))
            bad['files']['labevents']['file_sha256'] = '0' * 64
            with self.assertRaisesRegex(w9.Stop, 'PIN_MISMATCH:labevents'):
                w9.locate(bad, f.icu, f.hosp)
            with self.assertRaisesRegex(w9.Stop, 'INPUT_IN_REPOSITORY'):
                w9.locate(f.pin, ROOT / 'data', f.hosp)
            paths, inputs = w9.locate(f.pin, f.icu, f.hosp)
            text = w9.dumps(w9.build_report(paths, inputs))
            self.assertNotIn(str(tmp), text)
            self.assertNotIn(str(Path.home()), text)

    def test_17_no_repository_imports(self):
        tree = ast.parse((ROOT / w9.THIS).read_text(encoding='utf-8'))
        names = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                names |= {a.name.split('.')[0] for a in node.names}
            elif isinstance(node, ast.ImportFrom):
                names.add((node.module or '').split('.')[0])
        local = {p.stem for p in ROOT.iterdir()} | {p.stem for p in (ROOT / 'tools').glob('*.py')}
        self.assertFalse(names & local - set(sys.stdlib_module_names if hasattr(sys, 'stdlib_module_names') else ()), names & local)
        self.assertIn(w9.PROFILE, (ROOT / w9.THIS).read_text(encoding='utf-8'))

    def test_18_committed_report_binding(self):
        """Duplicates the provenance gate for this report: fails on any edit to the tool or the pin until it is regenerated."""
        path = ROOT / w9.REPORT
        if not path.is_file():
            self.skipTest('report not generated yet')
        rep = json.loads(path.read_text(encoding='utf-8'))
        self.assertEqual(rep['profile'], w9.PROFILE)
        self.assertEqual(rep['artifacts'], {f: hashlib.sha256((ROOT / f).read_bytes()).hexdigest() for f in (w9.THIS, w9.PIN)})
        self.assertEqual(rep['result_sha256'], w9.result_digest(rep))


if __name__ == '__main__':
    unittest.main()
