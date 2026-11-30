"""Offline-only four-file update/rollback rehearsal in a fresh private directory.
Never replaces an installed file, writes a live receipt, or launches trading.
"""
import argparse
import os
import tempfile
import json
from pathlib import Path
import audit_no11_friday_successor as a

DISPLAY = {
 'no11_oneclick_display_anytime.py': (
 'b89bbe94a9557fb329abde80aa22586d45a924db57c70ee0818bd3b07914ab2f',
 'a0d3cb46a0dced99387f30288c998a74d363a1b33dee61eb3431d041994e43b0'),
 'oneclick-display-anytime.contract.json': (
 'f2b75282c703a8304d29d7fafa6935e1228ac1dbacd502cce7eb9e3b4a537efb',
 '7e21225b603c926cee876632d95907606e07cd7999374bbc399e2bd4239ccb99')
}

def replace(path, raw):
    tmp = path.with_name(path.name + '.rehearsal-tmp')
    with tmp.open('xb') as f:
        f.write(raw)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)
    a.need(path.read_bytes() == raw, 'REHEARSAL_READBACK')

def exercise(targets, before, after, fail_after=None):
    touched = []
    try:
        for i, path in enumerate(targets, 1):
            a.need(path.read_bytes() == before[path.name], 'REHEARSAL_CONCURRENT')
            touched.append(path)
            replace(path, after[path.name])
            if i == fail_after:
                raise RuntimeError('INJECTED_FAILURE')
    except Exception:
        for path in reversed(touched):
            replace(path, before[path.name])
        raise

def run(store, candidate, stage):
    evidence = a.audit(store, candidate)
    store, candidate, stage = a.safe(store, True), a.safe(candidate, True), a.safe(stage, True)
    engine = a.safe(a.read(store / 'automatic-inputs.json')[0]['engine'], True)
    home = a.safe(store / 'oneclick', True)
    pairs = [(engine / rel, candidate / rel) for rel in a.FILES]
    for name, pins in DISPLAY.items():
        old, new = a.safe(home / name), a.safe(stage / name)
        a.need((a.sha(old.read_bytes()), a.sha(new.read_bytes())) == pins, 'DISPLAY_PIN')
        pairs.append((old, new))
    before = {x.name: a.safe(x).read_bytes() for x, _ in pairs}
    after = {x.name: a.safe(y).read_bytes() for x, y in pairs}
    receipt, raw = a.read(stage / 'friday-source-successor-v1-install.json')
    checksum = receipt.pop('checkpointSha256', None)
    a.need(checksum == a.sha(a.encode(receipt)) and receipt.get('phase') == 'PREPARED'
           and receipt.get('orderTransmission') is False and receipt.get('productionReady') is False
           and receipt.get('historicalRecordSha256') == evidence['historicalRecordSha256']
           and receipt.get('sources') == {rel: {'beforeSha256': x['beforeSha256'], 'afterSha256': x['candidateSha256']} for rel, x in evidence['sourceCandidates'].items()},
           'PREPARED_RECEIPT')
    history = {name: a.safe(store / name).read_bytes() for name in (*a.RECORDS, 'oneclick-anytime-standby-v1-install.json')}
    with tempfile.TemporaryDirectory(prefix='ARK-FRIDAY-ROLLBACK-') as temp:
        root = Path(temp)
        targets = [root / x for x in before]
        for path in targets:
            path.write_bytes(before[path.name])
        for cut in range(1, len(targets)+1):
            try:
                exercise(targets, before, after, cut)
            except RuntimeError as e:
                a.need(str(e) == 'INJECTED_FAILURE', 'UNEXPECTED_FAILURE')
            else:
                raise ValueError('INJECTION_NOT_TRIGGERED')
            a.need(all(p.read_bytes() == before[p.name] for p in targets), 'ROLLBACK_MISMATCH')
        exercise(targets, before, after)
        a.need(all(p.read_bytes() == after[p.name] for p in targets), 'UPDATE_MISMATCH')
        exercise(targets, after, before)
        a.need(all(p.read_bytes() == before[p.name] for p in targets), 'RESTORE_MISMATCH')
    a.need(all(x.read_bytes() == before[x.name] for x, _ in pairs), 'PRODUCTION_CHANGED')
    a.need(all((store / name).read_bytes() == raw for name, raw in history.items()), 'HISTORY_CHANGED')
    print('FOUR_FILE_UPDATE_REHEARSAL=PASS')
    print('ROLLBACK_FAILURE_POINTS=4/4')
    print('RESTORE_REHEARSAL=PASS')
    print('HISTORICAL_RECORDS_UNCHANGED=True')
    print('PRODUCTION_FILES_CHANGED=False')
    print('ORDER_TRANSMISSION=False')

if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    for key in ('store', 'candidate-engine', 'stage'):
        p.add_argument('--' + key, type=Path, required=True)
    args = p.parse_args()
    run(args.store, args.candidate_engine, args.stage)
