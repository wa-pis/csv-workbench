"""Verify exact-run provenance, download full Actions wrappers and copy inner bytes unchanged."""
import concurrent.futures, hashlib, importlib.util, json, os, shutil, subprocess, sys, zipfile
from datetime import datetime, timezone
from pathlib import Path
root=Path.cwd(); base=root/'build/release-v040'; sha=sys.argv[1]; run_id=int(sys.argv[2])
def digest(p):
 with p.open('rb') as f: return hashlib.file_digest(f,'sha256').hexdigest()
run=json.loads((base/'ci-run.json').read_text()); jobs=json.loads((base/'ci-jobs.json').read_text())['jobs']; artifacts=json.loads((base/'ci-artifacts.json').read_text())['artifacts']
assert run['id']==run_id and run['head_sha']==sha and run['status']=='completed' and run['conclusion']=='success'
assert run['path']=='.github/workflows/desktop.yml' and run['event']=='push' and run['head_branch']=='main'
assert run['repository']['full_name']==run['head_repository']['full_name']=='wa-pis/csv-workbench'
assert {j['name'] for j in jobs}=={'build (macos-26)','build (macos-15-intel)','build (windows-2025)','build (ubuntu-24.04)'}
assert len(jobs)==4 and all(j['status']=='completed' and j['head_sha']==sha and j['run_id']==run_id and j['conclusion']=='success' and j['run_attempt']==run['run_attempt'] for j in jobs)
for j in jobs:
 required={'Test desktop and shared backend','Run uv run --locked --no-sync --extra desktop --extra build python scripts/build_desktop.py','Run actions/upload-artifact@v4'}
 observed=[s for s in j['steps'] if s['name'] in required]
 assert len(observed)==3 and {s['name'] for s in observed}==required and all(s['conclusion']=='success' for s in observed)
mapping={'windows-x64':('csv-workbench-Windows-X64','csv-workbench-Windows-AMD64.zip','zip'),'linux-x64':('csv-workbench-Linux-X64','csv-workbench-Linux-x86_64.tar.gz','tar.gz'),'macos-x64':('csv-workbench-macOS-X64','csv-workbench-Darwin-x86_64.zip','zip'),'macos-arm64':('csv-workbench-macOS-ARM64','csv-workbench-Darwin-arm64.zip','zip')}
assert len(artifacts)==4 and {a['name'] for a in artifacts}=={v[0] for v in mapping.values()}
spec=importlib.util.spec_from_file_location('old_upload_read_only',root/'scripts/upload_release_assets.py');helper=importlib.util.module_from_spec(spec);spec.loader.exec_module(helper)
os.environ['GH_TOKEN']=subprocess.check_output(['gh','auth','token'],text=True).strip()
for folder in ['wrappers','assets']:(base/folder).mkdir(exist_ok=True)
def prepare(item):
 platform,(name,inner,ext)=item;a=next(a for a in artifacts if a['name']==name)
 assert a['workflow_run']['id']==run_id and a['workflow_run']['head_sha']==sha and not a['expired'] and datetime.fromisoformat(a['expires_at'].replace('Z','+00:00'))>datetime.now(timezone.utc)
 wrapper=base/'wrappers'/f"artifact-{a['id']}.zip"; expected=a['digest'].removeprefix('sha256:')
 if not wrapper.exists():
  partial=wrapper.with_suffix('.part')
  for attempt in range(1,4):
   try:helper.download_wrapper(a['id'],a['size_in_bytes'],expected,partial)
   except Exception as error:
    print(f'{platform}: attempt {attempt}: {type(error).__name__}',flush=True)
    if attempt==3:raise RuntimeError('Artifact download attempts failed') from None
   else:partial.rename(wrapper);break
 assert wrapper.stat().st_size==a['size_in_bytes'] and digest(wrapper)==expected
 dest=base/'assets'/f'csv-workbench-v0.4.0-{platform}.{ext}'
 with zipfile.ZipFile(wrapper) as z:
  assert z.namelist()==[inner] and 0<z.getinfo(inner).file_size<2*1024**3
  if not dest.exists():
   with z.open(inner) as source, dest.open('xb') as output:shutil.copyfileobj(source,output,1024*1024)
  with z.open(inner) as source:inner_hash=hashlib.file_digest(source,'sha256').hexdigest()
  assert dest.stat().st_size==z.getinfo(inner).file_size and digest(dest)==inner_hash
 print(platform+': original complete wrapper and unchanged inner archive verified',flush=True)
 return dict(platform=platform,artifact_id=a['id'],artifact_name=name,artifact=a,wrapper_bytes=a['size_in_bytes'],wrapper_sha256_verified=expected,inner_archive=inner,release_asset=dest.name,bytes=dest.stat().st_size,sha256=inner_hash,inner_bytes_extracted_unchanged=True,rebuilt_or_repacked=False)
try:
 with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:packages=list(pool.map(prepare,mapping.items()))
finally:os.environ.pop('GH_TOKEN',None)
sums=''.join(f"{p['sha256']}  {p['release_asset']}\n" for p in sorted(packages,key=lambda p:p['release_asset'])).encode('ascii')
sums_path=base/'assets/SHA256SUMS'
if sums_path.exists():assert sums_path.read_bytes()==sums
else:sums_path.write_bytes(sums)
report=dict(source_commit=sha,version='0.4.0',ci=run,packages=packages,checksum_file=dict(name='SHA256SUMS',bytes=len(sums),sha256=hashlib.sha256(sums).hexdigest()),finished_utc=datetime.now(timezone.utc).isoformat())
(base/'package-provenance.json').write_text(json.dumps(report,indent=2)+'\n')
print('All four packages and SHA256SUMS prepared unchanged',flush=True)
