"""Compare two source snapshots against one trusted bounded specification."""
import hashlib
import tomllib

from contract_check import check
from effect_audit import audit


def compare_revisions(baseline, candidate, raw, origins=None):
    result = dict(format='axl.diff.v1', status='UNKNOWN', mode='bounded-mir',
                  contracts_sha256=hashlib.sha256(raw).hexdigest())
    old = audit(baseline)
    new = audit(candidate, baseline=old.get('functions'), origins=origins)
    for side, report in [('baseline', old), ('candidate', new)]:
        result[side+'_sha256'] = report['source_sha256']
    for side, report in [('baseline', old), ('candidate', new)]:
        if report['status'] == 'UNKNOWN':
            return dict(result, stage=side+'_audit', error=report['error'])
    result['locations'] = new.get('locations', {})
    before, after = old['functions'], new['functions']
    result.update(added=sorted(after.keys()-before.keys()),
                  removed=sorted(before.keys()-after.keys()),
                  new_effects=new['violations'])
    if new['violations']:
        return dict(result, status='FAIL', stage='effects')

    # Use identical contract bytes and key each observation by named inputs.
    left, right = {}, {}
    original = check(baseline, raw, observations=left)
    result['baseline_check'] = original
    if original['status'] != 'PASS':
        return dict(result, stage='baseline_contracts', error='unconfirmed reference')
    targets = tomllib.loads(raw.decode())['functions']
    missing = sorted(targets.keys()-after.keys())
    if missing:
        return dict(result, status='FAIL', stage='missing_functions', missing=missing)
    changed = check(candidate, raw, observations=right)
    result['candidate_check'] = changed
    if changed['status'] != 'PASS':
        return dict(result, status=changed['status'], stage='candidate_contracts')
    if left.keys() != right.keys():
        return dict(result, stage='inputs', error='different tested signatures or domains')

    def order(key):
        name, pairs = key
        return sum(abs(x) for _,x in pairs), name, pairs

    mismatches = [key for key in left if left[key] != right[key]]
    result.update(compared=len(left), mismatches=len(mismatches), stage='results')
    if mismatches:
        key = min(mismatches, key=order)
        result['counterexample'] = dict(function=key[0], inputs=dict(key[1]),
                                        baseline=left[key], candidate=right[key])
    result['status'] = 'FAIL' if mismatches else 'PASS'
    return result
