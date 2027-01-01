import json,subprocess
from pathlib import Path
b=Path('build/release-v040');r=json.loads((b/'publication-response.json').read_text());m=json.loads((b/'package-provenance.json').read_text());expected={p['release_asset']:(p['bytes'],p['sha256']) for p in m['packages']};cs=m['checksum_file'];expected['SHA256SUMS']=(cs['bytes'],cs['sha256'])
assert r['draft'] is False and r['prerelease'] is False and r['tag_name']=='v0.4.0' and r['target_commitish']==m['source_commit']
assert len(r['assets'])==5 and {a['name'] for a in r['assets']}==set(expected)
assets=[]
for a in r['assets']:
 size,hsh=expected[a['name']];url=f"https://github.com/wa-pis/csv-workbench/releases/download/v0.4.0/{a['name']}"
 assert a['state']=='uploaded' and a['size']==size and a['digest']=='sha256:'+hsh and a['browser_download_url']==url
 assets.append(dict(id=a['id'],name=a['name'],bytes=size,sha256=hsh,url=url))
obj=dict(repository='wa-pis/csv-workbench',source_commit=m['source_commit'],tag='v0.4.0',release_id=r['id'],ci_run_id=m['ci']['id'],assets=assets)
(b/'public-expected.json').write_text(json.dumps(obj,indent=2)+'\n');print('Pinned public manifest:',len(assets),'canonical assets; release',r['id'])
