"""E1a's negative control: a copy of a cohort with everything the mention stage must not read deleted.

The generator's truth, its data-quality cases, every record's and mention's truth link, and every record's own
mentions. `patterns/mention_layer.py` and `tools/e1_gold_layer.py` name none of these (an AST test); this module is the
one place that does, to delete them: with a layer, the wrapper's output must be byte-identical on the cohort and on this
copy (E1a rule 3(c)). It only deletes; it reads nothing it keeps.
"""
import json


def strip(cohort):
    """A deep copy of `cohort` without the truth, the data-quality cases, the truth links and the own mentions."""
    out = json.loads(json.dumps(cohort))
    for patient in out['patients']:
        patient.pop('truth', None)
        patient['quality'] = []
        for record in patient['records']:
            record.pop('truth_event_id', None)
            record.pop('mentions', None)
    return out
