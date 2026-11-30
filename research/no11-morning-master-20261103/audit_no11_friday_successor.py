"""Read-only successor evidence for the exact locally tested Friday candidates.
No installer, no production writes, no authorization, no broker or Excel IO.
"""
import argparse
import ast
import base64
import hashlib
import json
from pathlib import Path

FILES = {
    'tools/no11_received_session_bootstrap.py': (
        '299e83def3e8dc71c449dfa6abcc2511f16dd350',
        'c33ca9ac3d529d20c7c6f4f40bb9aa0c1df9d484'),
    'tools/no11_verified_weekly_shadow_scope.mjs': (
        'b777b944379c7c6dda15eac10ddda5959ab181c8',
        '0f966ef1c52e29764f667396314be506948cfe38'),
}
RECORDS = ('afterclose-source-repair-v1-install.json',
           'oneclick-display-v2-install.json',
           'oneclick-display-v2-overlay-compat-install.json')

def need(ok, reason):
    if not ok:
        raise ValueError('FRIDAY_SUCCESSOR_' + reason)

def safe(p, directory=False):
    p = Path(p)
    need(p.is_absolute(), 'ABSOLUTE_PATH')
    for q in (p, *p.parents):
        need(not q.is_symlink() and not (getattr(q.lstat(), 'st_file_attributes', 0) & 1024),
             'REPARSE_PATH')
    need(p.is_dir() if directory else p.is_file(), 'TYPE')
    return p

def sha(b):
    return hashlib.sha256(b).hexdigest()

def blob(b):
    return hashlib.sha1(b'blob ' + str(len(b)).encode() + b'\0' + b).hexdigest()

def encode(obj):
    return (json.dumps(obj, sort_keys=True, ensure_ascii=False, allow_nan=False,
                       separators=(',', ':')) + '\n').encode('utf-8')

def read(p):
    def unique(pairs):
        out = {}
        for key, value in pairs:
            need(key not in out, 'DUPLICATE_KEY')
            out[key] = value
        return out
    raw = safe(p).read_bytes()
    need(0 < len(raw) <= 32_000_000, 'RECORD_SIZE')
    obj = json.loads(raw.decode('utf-8-sig'), object_pairs_hook=unique)
    need(type(obj) is dict, 'RECORD_TYPE')
    return obj, raw

def audit(store, candidate):
    store, candidate = safe(store, True), safe(candidate, True)
    binding, binding_raw = read(store / 'automatic-inputs.json')
    settings, settings_raw = read(store / 'settings.json')
    need(binding.get('schemaId') == 'ARK_NO11_AUTOMATIC_LAUNCHER_BINDING_V1'
         and binding.get('orderTransmission') is False, 'BINDING')
    need(settings.get('schemaId') == 'ARK_NO11_UNIFIED_LAUNCHER_SETTINGS_V1'
         and settings.get('sameDayApprovalRequired') is True
         and settings.get('automaticOrderAuthorization') is False
         and settings.get('orderTransmission') is False, 'SETTINGS')
    engine = safe(binding['engine'], True)
    need(engine != candidate and engine not in candidate.parents
         and candidate not in engine.parents, 'CANDIDATE_NOT_SEPARATE')
    evidence = {}
    for rel, (old, new) in FILES.items():
        live = safe(engine / rel).read_bytes()
        staged = safe(candidate / rel).read_bytes()
        need(blob(live) == old and blob(staged) == new, 'SOURCE_PIN')
        if rel.endswith('.py'):
            ast.parse(staged.decode('utf-8-sig'))
        evidence[rel] = {'beforeSha256': sha(live), 'candidateSha256': sha(staged),
                         'beforeBlob': old, 'candidateBlob': new}
    historical = {}
    for name in RECORDS:
        obj, raw = read(store / name)
        checksum = obj.pop('checkpointSha256', None)
        need(checksum == sha(encode(obj)), 'HISTORICAL_CHECKSUM')
        need(obj.get('phase') == 'COMPLETE' and obj.get('orderTransmission') is False,
             'HISTORICAL_PHASE')
        historical[name] = sha(raw)
        if name == RECORDS[0]:
            need(obj.get('kind') == 'ARK_NO11_AFTERCLOSE_SOURCE_REPAIR_V1', 'REPAIR_KIND')
            entry = obj['entries']['BOOTSTRAP']
            rel = 'tools/no11_received_session_bootstrap.py'
            need(Path(entry['path']) == engine / rel and
                 entry['afterSha256'] == evidence[rel]['beforeSha256'] and
                 sha(base64.b64decode(entry['after'], validate=True)) == entry['afterSha256'],
                 'BOOTSTRAP_PREDECESSOR')
            rel = 'tools/no11_verified_weekly_shadow_scope.mjs'
            need(obj['frozen'].get(str(engine / rel)) == evidence[rel]['beforeSha256'],
                 'VALIDATOR_PREDECESSOR')
    return {'schemaId': 'ARK_NO11_FRIDAY_SUCCESSOR_READONLY_AUDIT_V1',
            'status': 'CANDIDATE_LINEAGE_ONLY', 'historicalRecordSha256': historical,
            'sourceCandidates': evidence, 'bindingSha256': sha(binding_raw),
            'settingsSha256': sha(settings_raw), 'productionFilesChanged': False,
            'productionReady': False, 'orderTransmission': False}

if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--store', required=True, type=Path)
    p.add_argument('--candidate-engine', required=True, type=Path)
    a = p.parse_args()
    print(json.dumps(audit(a.store, a.candidate_engine), ensure_ascii=True, indent=2))
