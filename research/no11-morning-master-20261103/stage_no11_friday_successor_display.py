"""Stage-only display successor compatibility; never install or authorize orders."""
import argparse
import ast
import hashlib
import json
from pathlib import Path
import audit_no11_friday_successor as audit

DISPLAY = 'no11_oneclick_display_anytime.py'
CONTRACT = 'oneclick-display-anytime.contract.json'
RECEIPT = 'friday-source-successor-v1-install.json'
OLD = """            if Path(entry['path']) != expected or sha(expected.read_bytes()) != entry['afterSha256']:
                raise ValueError('REPAIR_CHANGED')"""
NEW = """            if Path(entry['path']) != expected:
                raise ValueError('REPAIR_CHANGED')
            if sha(expected.read_bytes()) != entry['afterSha256']:
                if key != 'BOOTSTRAP' or not friday_successor_evidence(store, engine, r):
                    raise ValueError('REPAIR_CHANGED')"""
HELPER = '''
def friday_successor_evidence(store, engine, predecessor):
    """Recognize only the exact reviewed source pair with separate completed evidence."""
    try:
        receipt = load(Path(store) / 'friday-source-successor-v1-install.json', root=store)
        checksum = receipt.pop('checkpointSha256', None)
        raw = (json.dumps(receipt, sort_keys=True, ensure_ascii=False, allow_nan=False, separators=(',', ':')) + '\\n').encode()
        if checksum != sha(raw) or receipt.get('schemaId') != 'ARK_NO11_FRIDAY_SOURCE_SUCCESSOR_V1' or receipt.get('phase') != 'COMPLETE' or receipt.get('orderTransmission') is not False or receipt.get('productionReady') is not False:
            return False
        pins = {
            'tools/no11_received_session_bootstrap.py': ('8e265089833e3443867bf19e3b0525525f8e84edd6c717537ed01cc01ba70afb', '48b8ef2cc14d4c4dc5d33a36a71ba591758065fe50659f9a31a5d34cee104742'),
            'tools/no11_verified_weekly_shadow_scope.mjs': ('5ebe67eb2f387523f36c843f564d3381876031fde5fdc1f605d91711923e376d', '540540548837fa93b51adc6a4746ebb8e681ce6893baa77ab7f3ebfc3beb920c'),
        }
        old_records = ('afterclose-source-repair-v1-install.json', 'oneclick-display-v2-install.json', 'oneclick-display-v2-overlay-compat-install.json')
        if receipt.get('historicalRecordSha256') != {name: sha(safe(Path(store) / name, root=store).read_bytes()) for name in old_records}:
            return False
        if predecessor['entries']['BOOTSTRAP']['afterSha256'] != pins['tools/no11_received_session_bootstrap.py'][0] or predecessor['frozen'].get(str(engine / 'tools/no11_verified_weekly_shadow_scope.mjs')) != pins['tools/no11_verified_weekly_shadow_scope.mjs'][0]:
            return False
        expected = {rel: {'beforeSha256': before, 'afterSha256': after} for rel, (before, after) in pins.items()}
        if receipt.get('sources') != expected:
            return False
        return all(sha(safe(engine / rel, root=engine).read_bytes()) == after for rel, (_, after) in pins.items())
    except (OSError, ValueError, TypeError, KeyError):
        return False

'''

def transform(raw):
    bom = b'\xef\xbb\xbf' if raw.startswith(b'\xef\xbb\xbf') else b''
    text = raw.decode('utf-8-sig')
    nl = '\r\n' if '\r\n' in text else '\n'
    text = text.replace('\r\n', '\n')
    anchor = 'def repair_evidence(store, binding):'
    audit.need('\r' not in text and text.count(OLD) == 1 and text.count(anchor) == 1 and 'def friday_successor_evidence(' not in text, 'DISPLAY_ANCHOR')
    changed = text.replace(OLD, NEW, 1).replace(anchor, HELPER + anchor, 1)
    audit.need(changed.replace(HELPER, '', 1).replace(NEW, OLD, 1) == text, 'DISPLAY_REVERSIBLE')
    ast.parse(changed)
    return bom + changed.replace('\n', nl).encode('utf-8')

def stage(store, candidate, output):
    evidence = audit.audit(store, candidate)
    store, output = audit.safe(store, True), audit.safe(output, True)
    audit.need(store != output and store not in output.parents, 'OUTPUT_NOT_SEPARATE')
    home = audit.safe(store / 'oneclick', True)
    old = audit.safe(home / DISPLAY).read_bytes()
    # Exact observed installed source; do not silently transform unknown variants.
    audit.need(audit.blob(old) == '9341e6a09072115c712cf232d33fe21e95982794', 'DISPLAY_SOURCE_PIN')
    contract, raw = audit.read(home / CONTRACT)
    audit.need(contract.get('schemaId') == 'ARK_NO11_ONECLICK_DISPLAY_ANYTIME_INSTALL_V1' and contract.get('orderTransmission') is False and contract.get('displaySha256') == audit.sha(old), 'DISPLAY_CONTRACT')
    audit.need(contract.get('legacyStatusSha256') == audit.sha(audit.safe(home / 'oneclick_status.py').read_bytes()), 'DISPLAY_LEGACY_PIN')
    anytime, anytime_raw = audit.read(store / 'oneclick-anytime-standby-v1-install.json')
    checksum = anytime.pop('checkpointSha256', None)
    audit.need(checksum == audit.sha(audit.encode(anytime)) and
               anytime.get('kind') == 'ARK_NO11_ANYTIME_SAME_DAY_STANDBY_INSTALL_V1' and
               anytime.get('phase') == 'COMPLETE' and anytime.get('orderTransmission') is False and
               anytime['fileSha256'][DISPLAY] == audit.sha(old) and
               anytime['fileSha256'][CONTRACT] == audit.sha(raw), 'ANYTIME_PREDECESSOR')
    after = transform(old)
    new_contract = dict(contract, displaySha256=audit.sha(after))
    receipt = {'schemaId': 'ARK_NO11_FRIDAY_SOURCE_SUCCESSOR_V1', 'phase': 'PREPARED',
               'historicalRecordSha256': evidence['historicalRecordSha256'],
               'sources': {rel: {'beforeSha256': x['beforeSha256'], 'afterSha256': x['candidateSha256']} for rel, x in evidence['sourceCandidates'].items()},
               'productionReady': False, 'orderTransmission': False}
    receipt['checkpointSha256'] = audit.sha(audit.encode(receipt))
    for name, data in ((DISPLAY, after), (CONTRACT, audit.encode(new_contract)), (RECEIPT, audit.encode(receipt))):
        with (output / name).open('xb') as f:
            f.write(data)
    return {'status': 'DISPLAY_CANDIDATE_ONLY', 'displayBeforeSha256': audit.sha(old),
            'displayAfterSha256': audit.sha(after), 'contractBeforeSha256': audit.sha(raw),
            'contractAfterSha256': audit.sha(audit.encode(new_contract)),
            'receiptPhase': 'PREPARED', 'productionFilesChanged': False, 'orderTransmission': False}

if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    for key in ('store', 'candidate-engine', 'output'):
        p.add_argument('--' + key, type=Path, required=True)
    args = p.parse_args()
    print(json.dumps(stage(args.store, args.candidate_engine, args.output), indent=2))
