"""Pinned v0.4.0 original archive delivery. Upload and publication are separate."""
import hashlib,json,subprocess,sys
from pathlib import Path
repo='wa-pis/csv-workbench';sha='041291bc22ba501d81d326e2c66866d2dd1b8930';run_id=53112524478;tag='v0.4.0';base=Path('build/release-v040')
def api(path):return json.loads(subprocess.check_output(['gh','api','repos/'+repo+'/'+path],text=True))
def digest(p):
 with p.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()
lock=json.loads((base/'reviewed-package-lock.json').read_text())
assert lock['source_commit']==sha and lock['ci_run_id']==run_id
for name in ['package-provenance.json','package-inspection.json','github-release-notes.md']:
 assert digest(base/name)==lock['files'][name]
manifest=json.loads((base/'package-provenance.json').read_text());inspection=json.loads((base/'package-inspection.json').read_text());rid=lock['release_id']
assert manifest['source_commit']==sha and manifest['version']=='0.4.0' and manifest['ci']['id']==run_id
assert {p['platform'] for p in manifest['packages']}=={'windows-x64','linux-x64','macos-x64','macos-arm64'} and len(manifest['packages'])==4
assert inspection['accepted'] is True and inspection['complete_matrix_accepted'] is True and inspection['helper_unchanged'] is True and inspection['expected_version']=='0.4.0'
expected={p['release_asset']:(p['bytes'],p['sha256']) for p in manifest['packages']};cs=manifest['checksum_file'];expected['SHA256SUMS']=(cs['bytes'],cs['sha256'])
assert {n:list(v) for n,v in expected.items()}==lock['assets'] and len(expected)==5
assert len(inspection['packages'])==4
for p in inspection['packages']:
 assert p['accepted'] and p['archive_unchanged'] and p['archive']['sha256']==expected[Path(p['archive']['path']).name][1]
for name,(size,hsh) in expected.items():p=base/'assets'/name;assert p.is_file() and p.stat().st_size==size and digest(p)==hsh
sums=''.join(f'{h}  {n}\n' for n,(_,h) in sorted(expected.items()) if n!='SHA256SUMS').encode('ascii');assert (base/'assets/SHA256SUMS').read_bytes()==sums
notes=(base/'github-release-notes.md').read_text().rstrip()
def verify_remote(*,draft=True,full=False):
 run=api(f'actions/runs/{run_id}');assert run['head_sha']==sha and run['run_attempt']==manifest['ci']['run_attempt'] and run['status']=='completed' and run['conclusion']=='success' and run['repository']['full_name']==repo and run['head_repository']['full_name']==repo and run['path']=='.github/workflows/desktop.yml' and run['head_branch']=='main' and run['event']=='push'
 obj=api(f'git/ref/tags/{tag}')['object']
 for _ in range(4):
  if obj['type']=='commit':break
  assert obj['type']=='tag';obj=api('git/tags/'+obj['sha'])['object']
 assert obj['type']=='commit' and obj['sha']==sha
 release=api(f'releases/{rid}')
 if draft:
  matching=[r['id'] for r in api('releases?per_page=100') if r['tag_name']==tag];assert matching==[rid]
 else:assert api('releases/tags/'+tag)['id']==rid
 assert release['id']==rid and release['tag_name']==tag and release['target_commitish']==sha and release['draft'] is draft and release['prerelease'] is False
 assert release['body'].replace('\r\n','\n').rstrip()==notes
 names={a['name'] for a in release['assets']};assert len(names)==len(release['assets']) and names<=set(expected)
 if full:assert names==set(expected)
 for a in release['assets']:assert a['state']=='uploaded' and (a['size'],a['digest'])==(expected[a['name']][0],'sha256:'+expected[a['name']][1])
 return release,run
if sys.argv[1]=='upload':
 release,run=verify_remote();(base/'upload-preflight.json').write_text(json.dumps({'release':release,'source_ci':run,'expected':expected},indent=2)+'\n')
 # Re-read identity and accepted attachment set immediately before the no-overwrite write.
 release,_=verify_remote();names={a['name'] for a in release['assets']};missing=[str(base/'assets'/n) for n in expected if n not in names]
 if missing:
  done=subprocess.run(['gh','release','upload',tag,*missing,'--repo',repo],capture_output=True,timeout=600)
  if done.returncode:raise RuntimeError('gh release upload failed; returncode '+str(done.returncode))
 final,_=verify_remote(full=True);(base/'uploaded-draft.json').write_text(json.dumps(final,indent=2)+'\n');print(f'Verified draft {rid}: all five uploaded asset IDs, sizes and server digests')
elif sys.argv[1]=='publish':
 release,run=verify_remote(full=True);(base/'publication-preflight.json').write_text(json.dumps({'release':release,'source_ci':run,'expected':expected},indent=2)+'\n')
 verify_remote(full=True)
 subprocess.run(['gh','release','edit',tag,'--repo',repo,'--draft=false','--latest'],check=True,capture_output=True,timeout=90)
 final,_=verify_remote(draft=False,full=True);assert api('releases/latest')['id']==rid
 (base/'publication-response.json').write_text(json.dumps(final,indent=2)+'\n');print(f'Published {final["html_url"]}: {final["published_at"]}')
else:raise ValueError('upload or publish required')
