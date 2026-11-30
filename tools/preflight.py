#!/usr/bin/env python3
from __future__ import annotations
from pathlib import Path
import argparse, json, os, sys, tempfile, tomllib, zipfile
from openpyxl import load_workbook
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from project.environment import resolve_environment
from project.governance import automation_contract_problems
ENVIRONMENT=resolve_environment(ROOT)
BRAIN=ENVIRONMENT.brain_path
SCHEMA=json.loads(ENVIRONMENT.schema_path.read_text())

def main():
    parser=argparse.ArgumentParser(description='Validate the deployment without activating it')
    parser.add_argument('--automations-root',type=Path,default=Path.home()/'.codex'/'automations')
    parser.add_argument('--mail-operation',choices=['gmail','outreach','portal'])
    parser.add_argument('--mail-profile-json',help='fresh connector profile for a live mail-dependent workflow')
    parser.add_argument('--portal-email')
    args=parser.parse_args()
    problems=[]
    if not BRAIN.exists(): problems.append('brain workbook missing')
    elif not zipfile.is_zipfile(BRAIN): problems.append('brain workbook is not a valid xlsx zip container')
    schema_version=SCHEMA.get('version')
    if not isinstance(schema_version,int) or schema_version < 1:
        problems.append('invalid schema version in schema file')
    required={
        'AGENTS.md':ROOT/'AGENTS.md',
        'START_HERE.md':ROOT/'START_HERE.md',
        'persona identity':ENVIRONMENT.private_persona_root/'anissa_identity.md',
        'verified profile':ENVIRONMENT.profile_root/'verified_profile.json',
        'canonical workbook':BRAIN,
    }
    if not (ENVIRONMENT.private_persona_root/'anissa_identity.md').exists():
        required['clean persona identity']=ENVIRONMENT.public_persona_root/'identity.md'
        required.pop('persona identity')
    for label,path in required.items():
        if not path.exists(): problems.append(f'missing {label}: {path}')
    settings=json.loads(ENVIRONMENT.runtime_settings_path.read_text())
    release=json.loads((ROOT/'manifest.json').read_text())
    if settings.get('package_version') != release.get('version'):
        problems.append('runtime package_version does not match checked-out release')
    mode=settings.get('mode')
    authorized=settings.get('go_live_authorized')
    if mode not in {'SETUP','LIVE'}: problems.append(f'unsupported runtime mode: {mode!r}')
    if mode == 'SETUP' and authorized is not False:
        problems.append('SETUP mode requires go_live_authorized=false')
    if mode == 'LIVE' and authorized is not True:
        problems.append('LIVE mode requires go_live_authorized=true')
    if BRAIN.exists() and zipfile.is_zipfile(BRAIN):
        wb=load_workbook(BRAIN,read_only=False,data_only=False)
        missing=sorted(set(SCHEMA['sheets'])-set(wb.sheetnames))
        if missing: problems.append(f'missing workbook sheets: {missing}')
        control={row[0]:row[1] for row in wb['CONTROL'].iter_rows(min_row=2,values_only=True) if row[0]}
        from logic.working_links import working_link_max_age
        try:
            working_link_max_age(control)
        except (ValueError, TypeError, OverflowError):
            problems.append('working-link freshness policy is invalid')
        from project.application_assistance import CONTROL_KEY, assistance_policy_version
        try:
            assistance_policy_version(control)
        except ValueError as exc:
            problems.append(str(exc))
        if control.get('planning_mode') not in (None,'','FLAT','BUCKET_FIRST'):
            problems.append('unsupported agenda planning mode')
        if (control.get('planning_mode') == 'BUCKET_FIRST'
                or control.get('canonical_application_email') or CONTROL_KEY in control):
            from logic.mail_identity import check_mail_identity
            expected=control.get('canonical_application_email')
            if not check_mail_identity(expected,{'email':expected})['ok']:
                problems.append('canonical application mail identity is missing or invalid')
            try:
                from logic.application_buckets import build_application_buckets
                from datetime import date
                metadata=json.loads(control.get('application_bucket_metadata') or '{}')
                build_application_buckets([],[],metadata,as_of=date.today())
            except (ValueError,TypeError,AttributeError):
                problems.append('application bucket metadata is invalid')
        if args.mail_operation or args.mail_profile_json is not None:
            from logic.mail_identity import check_mail_identity
            try:
                profile=json.loads(args.mail_profile_json) if args.mail_profile_json else None
            except (ValueError,TypeError):
                profile=None
            identity=check_mail_identity(control.get('canonical_application_email'),profile,
                operation=args.mail_operation or 'gmail',portal_email=args.portal_email)
            if not identity['ok']: problems.append('mail identity check blocked: '+identity['reason'])
        if control.get('schema_version') != schema_version:
            problems.append('workbook CONTROL schema_version does not match schema file')
        if str(control.get('package_version') or '') != str(settings.get('package_version') or ''):
            problems.append('workbook CONTROL package_version does not match runtime settings')
        if control.get('setup_mode') != mode:
            problems.append('workbook CONTROL setup_mode does not match runtime mode')
        for sheet,expected in SCHEMA['sheets'].items():
            if not expected or sheet not in wb.sheetnames: continue
            actual=[c.value for c in wb[sheet][1]][:len(expected)]
            if actual != expected: problems.append(f'header mismatch on {sheet}')
        wb.close()
    for folder in [ENVIRONMENT.backup_root/'daily',ENVIRONMENT.backup_root/'weekly',ENVIRONMENT.lock_path.parent]:
        folder.mkdir(parents=True,exist_ok=True)
        try:
            fd,probe=tempfile.mkstemp(prefix='.preflight-',dir=folder)
            os.close(fd); Path(probe).unlink(missing_ok=True)
        except OSError as exc:
            problems.append(f'not writable: {folder} ({exc})')
    automations=args.automations_root
    records={}
    active_anissa=[]
    if automations.exists():
        for path in automations.glob('*/automation.toml'):
            record=tomllib.loads(path.read_text(encoding='utf-8'))
            records[path.parent.name]=record
            if 'anissa' in str(record).lower() and record.get('status') == 'ACTIVE':
                active_anissa.append(path.parent.name)
    bindings=settings.get('automation_bindings') or {}
    if mode == 'SETUP':
        if bindings: problems.append('SETUP mode must not contain automation bindings')
        if active_anissa: problems.append(f'Anissa automations active during SETUP: {active_anissa}')
    elif mode == 'LIVE':
        if not bindings: problems.append('LIVE mode requires automation bindings')
    workers=tuple(json.loads(ENVIRONMENT.worker(identifier).settings_path.read_text())
                  for identifier in ENVIRONMENT.worker_ids)
    problems.extend(automation_contract_problems(settings,records,workers))
    if problems:
        print('PREFLIGHT FAILED')
        for x in problems: print('-',x)
        raise SystemExit(1)
    print('PREFLIGHT OK')
    print('- mail identity: live workflow checked' if args.mail_operation or args.mail_profile_json is not None else '- mail identity: configuration only; fresh connector verification required before mail work')
    print(f'- package mode: {mode}')
    print('- brain workbook present')
    print(f'- schema version: {schema_version}')
    print('- workbook sheets and headers match schema')
    print('- lock and backup directories writable')
    print(f'- go-live authorization: {str(authorized).lower()}')
    if mode == 'SETUP':
        print('- no active Anissa automation found')
        print('- no automation activation performed')
    else:
        print(f'- active bound Anissa automations: {len(bindings)}')
if __name__=='__main__': main()
