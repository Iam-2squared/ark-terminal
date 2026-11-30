"""Explicit maintenance-only source migration; no engine launch or order actions.
Preserve historical receipts, require exact source pins and maintenance gate.
A PREPARED record survives interruption. Rollback is explicit and hash-bound.
"""
import argparse
import importlib.util
import json
import os
from pathlib import Path
import sys
import tempfile
import audit_no11_friday_successor as audit
import rehearse_no11_friday_update as rehearsal

RECEIPT = 'friday-source-successor-v1-install.json'
SCHEMA = 'ARK_NO11_FRIDAY_SOURCE_SUCCESSOR_V1'
EXTRA = ('oneclick-anytime-standby-v1-install.json',
         'oneclick-preopen-browser-v1-install.json',
         'preopen-browser-window-v2-install.json',
         'automatic-inputs.json', 'settings.json')
PIN = {
    'no11_received_session_bootstrap.py': (
        '8e265089833e3443867bf19e3b0525525f8e84edd6c717537ed01cc01ba70afb',
        '48b8ef2cc14d4c4dc5d33a36a71ba591758065fe50659f9a31a5d34cee104742'),
    'no11_verified_weekly_shadow_scope.mjs': (
        '5ebe67eb2f387523f36c843f564d3381876031fde5fdc1f605d91711923e376d',
        '540540548837fa93b51adc6a4746ebb8e681ce6893baa77ab7f3ebfc3beb920c'),
    **rehearsal.DISPLAY,
}
def need(ok, code):
    audit.need(ok, code)

def sealed(path):
    value, _ = audit.read(path)
    need(value.pop('checkpointSha256', None) == audit.sha(audit.encode(value)), 'TRANSACTION_SEAL')
    return value

def protected(store):
    return {name: audit.sha(audit.safe(store / name).read_bytes())
            for name in (*audit.RECORDS, *EXTRA)}

def pairs_for(store, candidate, stage):
    binding, _ = audit.read(store / 'automatic-inputs.json')
    settings, _ = audit.read(store / 'settings.json')
    need(binding.get('schemaId') == 'ARK_NO11_AUTOMATIC_LAUNCHER_BINDING_V1'
         and binding.get('orderTransmission') is False
         and settings.get('schemaId') == 'ARK_NO11_UNIFIED_LAUNCHER_SETTINGS_V1'
         and settings.get('orderTransmission') is False
         and settings.get('automaticOrderAuthorization') is False
         and settings.get('sameDayApprovalRequired') is True, 'AUTHORITY_CHANGED')
    engine = audit.safe(binding['engine'], True)
    home = audit.safe(store / 'oneclick', True)
    for external in (candidate, stage):
        need(all(external != p and p not in external.parents and external not in p.parents
                 for p in (engine, store)), 'STAGING_NOT_SEPARATE')
    return [(audit.safe(engine / rel), audit.safe(candidate / rel)) for rel in audit.FILES] + [
        (audit.safe(home / name), audit.safe(stage / name)) for name in rehearsal.DISPLAY]

def blob_hash(path):
    return audit.sha(path.read_bytes())

def validate_record(store, pairs, record):
    need(record.get('schemaId') == SCHEMA and record.get('phase') in ('PREPARED', 'COMPLETE', 'ROLLED_BACK')
         and record.get('productionReady') is False and record.get('orderTransmission') is False,
         'TRANSACTION_CONTRACT')
    need(record.get('protectedSha256') == protected(store), 'PROTECTED_CHANGED')
    need(record.get('historicalRecordSha256') == {k: record['protectedSha256'][k] for k in audit.RECORDS},
         'HISTORY_CHANGED')
    need(record.get('sources') == {rel: {'beforeSha256': PIN[Path(rel).name][0],
                                         'afterSha256': PIN[Path(rel).name][1]} for rel in audit.FILES},
         'SOURCE_RECORD_CHANGED')
    need(record.get('targetSha256') == {str(p): {'before': PIN[p.name][0], 'after': PIN[p.name][1]}
                                        for p, _ in pairs}, 'TARGET_RECORD_CHANGED')
    backup = audit.safe(record['backupDirectory'], True)
    need(backup.parent == store and backup.name.startswith('backup-friday-successor-'), 'BACKUP_PATH')
    for p, staged in pairs:
        before, after = PIN[p.name]
        need(blob_hash(audit.safe(backup / p.name)) == before and blob_hash(staged) == after,
             'BACKUP_OR_STAGE_CHANGED')
        need(blob_hash(p) in (before, after), 'TARGET_CHANGED')
    return backup

def restore(store, pairs, record, journal, n, m, original):
    backup = validate_record(store, pairs, record)
    for path, _ in reversed(pairs):
        m.gate()
        before = audit.safe(backup / path.name).read_bytes()
        current = path.read_bytes()
        need(audit.sha(current) in PIN[path.name], 'ROLLBACK_CONCURRENT')
        if current != before:
            original.replace_exact(path, current, before)
    need(all(blob_hash(p) == PIN[p.name][0] for p, _ in pairs), 'RESTORE_FAILED')
    need(protected(store) == record['protectedSha256'], 'PROTECTED_CHANGED')
    n.atomic(journal, dict(record, phase='ROLLED_BACK'))

def run(store, candidate, stage, modules, rollback):
    store, candidate, stage, modules = (audit.safe(p, True) for p in (store,candidate,stage,modules))
    sys.path.insert(0, str(modules))
    import no11_nightly_resume as n
    import install_no11_anytime_preopen as m
    import install_no11_oneclick_display_v2 as original
    journal = store / RECEIPT
    m.gate()
    with n.exclusive(store / 'unified-refresh-install.lock'):
        m.gate()
        pairs = pairs_for(store, candidate, stage)
        if journal.exists() or journal.is_symlink():
            record = sealed(journal)
            validate_record(store, pairs, record)
            if rollback:
                restore(store, pairs, record, journal, n, m, original)
                print('FRIDAY_SUCCESSOR=ROLLED_BACK')
                return
            need(record['phase'] == 'COMPLETE' and all(blob_hash(p) == PIN[p.name][1] for p,_ in pairs),
                 'EXISTING_TRANSACTION_REQUIRES_ROLLBACK')
            print('FRIDAY_SUCCESSOR=ALREADY_APPLIED')
            return
        need(not rollback, 'NO_TRANSACTION')
        evidence = audit.audit(store, candidate)
        prepared = sealed(stage / RECEIPT)
        need(prepared.get('schemaId') == SCHEMA and prepared.get('phase') == 'PREPARED'
             and prepared.get('historicalRecordSha256') == evidence['historicalRecordSha256']
             and prepared.get('sources') == {rel: {'beforeSha256': x['beforeSha256'],
                                                   'afterSha256': x['candidateSha256']}
                                            for rel,x in evidence['sourceCandidates'].items()}
             and prepared.get('productionReady') is False and prepared.get('orderTransmission') is False,
             'PREPARED_STAGE')
        for p, q in pairs:
            need((blob_hash(p), blob_hash(q)) == PIN[p.name], 'PRE_UPDATE_PIN')
        history = protected(store)
        backup = Path(tempfile.mkdtemp(prefix='backup-friday-successor-', dir=store))
        for p, _ in pairs:
            with (backup / p.name).open('xb') as f:
                f.write(p.read_bytes())
                f.flush()
                os.fsync(f.fileno())
            need(blob_hash(backup / p.name) == PIN[p.name][0], 'BACKUP_FAILED')
        record = dict(prepared, backupDirectory=str(backup), protectedSha256=history,
                      targetSha256={str(p): {'before': PIN[p.name][0], 'after': PIN[p.name][1]}
                                    for p,_ in pairs})
        need(protected(store) == history and not journal.exists(), 'CONCURRENT_RECORD')
        n.atomic(journal, record)
        try:
            for p, q in pairs:
                m.gate()
                validate_record(store, pairs, record)
                before, after = p.read_bytes(), q.read_bytes()
                need((audit.sha(before), audit.sha(after)) == PIN[p.name], 'CONCURRENT_TARGET')
                original.replace_exact(p, before, after)
            m.gate()
            validate_record(store, pairs, record)
            need(all(blob_hash(p) == PIN[p.name][1] for p,_ in pairs), 'INSTALL_READBACK')
            # The display contract remains independently checked. No status/launch action.
            display = store / 'oneclick/no11_oneclick_display_anytime.py'
            modspec = importlib.util.spec_from_file_location('ark_friday_installed_display', display)
            mod = importlib.util.module_from_spec(modspec)
            modspec.loader.exec_module(mod)
            need(callable(mod.native_inspector()), 'DISPLAY_CONTRACT')
            n.atomic(journal, dict(record, phase='COMPLETE'))
            need(mod.repair_evidence(store, audit.read(store / 'automatic-inputs.json')[0]) == 'APPLIED',
                 'DISPLAY_EVIDENCE')
            print('FRIDAY_SUCCESSOR=APPLIED')
            print('DISPLAY_EVIDENCE=APPLIED')
            print('BACKUP=' + str(backup))
            print('HISTORICAL_RECORDS_UNCHANGED=True')
        except Exception:
            # A newly active process or unknown bytes must block even rollback.
            # Leave the durable journal for explicit recovery in that case.
            try:
                restore(store, pairs, record, journal, n, m, original)
                print('FRIDAY_SUCCESSOR=ROLLED_BACK')
            except Exception:
                print('FRIDAY_SUCCESSOR=RECOVERY_REQUIRED')
            raise

if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    for key in ('store', 'candidate-engine', 'stage', 'modules'):
        p.add_argument('--' + key, type=Path, required=True)
    mode = p.add_mutually_exclusive_group(required=True)
    mode.add_argument('--apply', action='store_true')
    mode.add_argument('--rollback', action='store_true')
    args = p.parse_args()
    try:
        run(args.store, args.candidate_engine, args.stage, args.modules, args.rollback)
    finally:
        print('ORDER_TRANSMISSION=False')
