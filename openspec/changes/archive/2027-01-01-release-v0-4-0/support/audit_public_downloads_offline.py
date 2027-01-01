"""Synthetic offline verifier audit; never contacts a public release."""
import contextlib
import copy
import hashlib
import importlib.util
import io
import json
import socket
import sys
import tempfile
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent
HELPER = ROOT / 'verify_public_downloads.py'
SOURCE_HASH = hashlib.sha256(HELPER.read_bytes()).hexdigest()
spec = importlib.util.spec_from_file_location('audited_public_helper', HELPER)
m = importlib.util.module_from_spec(spec)
sys.dont_write_bytecode = True
spec.loader.exec_module(m)
socket.create_connection = lambda *a, **k: (_ for _ in ()).throw(AssertionError('NETWORK FORBIDDEN'))
m.time.sleep = lambda seconds: None
WORK = Path(tempfile.mkdtemp(prefix='offline-public-audit-', dir=ROOT))
CASES = []


def case(name, function, reject=False):
    try:
        function()
    except Exception as error:
        assert reject, (name, type(error).__name__, str(error))
        expected_error = m.VerificationError if reject is True else reject
        assert isinstance(error, expected_error), (name, type(error).__name__)
        CASES.append(dict(name=name, passed=True, outcome='rejected', error_type=type(error).__name__))
    else:
        assert not reject, name
        CASES.append(dict(name=name, passed=True, outcome='accepted'))


def hashed(data): return hashlib.sha256(data).hexdigest()


PAYLOADS = {name: ('SYNTHETIC:' + name).encode() for name in sorted(m.ARCHIVES)}
SUMS = ''.join(f'{hashed(PAYLOADS[n])}  {n}\n' for n in sorted(PAYLOADS)).encode()
PAYLOADS['SHA256SUMS'] = SUMS
EXPECTED = dict(repository=m.REPOSITORY, tag=m.TAG,
    source_commit='dfe90fd4e5b9e193b1cc42709e5a0aa2d47cc521', release_id=1234,
    ci_run_id=52713682823, assets=[dict(id=1000+i, name=n, bytes=len(b),
        sha256=hashed(b), url=f'https://github.com/{m.REPOSITORY}/releases/download/{m.TAG}/{n}')
        for i, (n, b) in enumerate(PAYLOADS.items(), 1)])


def fixture(value=EXPECTED, sums=SUMS):
    p = Path(tempfile.mkdtemp(prefix='fixture-', dir=WORK))
    (p/'expected.json').write_text(json.dumps(value), encoding='utf-8')
    (p/'SHA256SUMS').write_bytes(sums)
    return p


def load(value=EXPECTED, sums=SUMS):
    p = fixture(value, sums)
    return m.load_expected(p/'expected.json', p/'SHA256SUMS')


class Response:
    def __init__(self, status, body, headers=None, fault=False):
        self.status, self.body, self.headers = status, io.BytesIO(body), headers or {}
        self.fault, self.reads = fault, 0
    def __enter__(self): return self
    def __exit__(self, *args): return False
    def read(self, size):
        self.reads += 1
        if self.fault and self.reads == 2:
            raise ConnectionResetError('https://signed.invalid/?token=SYNTHETIC-SECRET')
        return self.body.read(min(size, 2) if self.fault else size)


class QueueHTTP:
    def __init__(self, responses, attempts=1):
        self.responses, self.attempts = list(responses), attempts
        self.redirects, self.metadata_requests = [], []
    def open(self, url, headers=None): return self.responses.pop(0)


SMALL = b'abcdefghijkl'
ASSET = dict(name='synthetic.bin', bytes=12, sha256=hashed(SMALL), url='https://github.com/synthetic')


def transfer(responses, attempts=1):
    p = Path(tempfile.mkdtemp(prefix='transfer-', dir=WORK)); record = dict(responses=[])
    m.download(QueueHTTP(responses, attempts), ASSET, p, 4, record)
    assert (p/'synthetic.bin').read_bytes() == SMALL and not (p/'synthetic.bin.part').exists()
    return record


def full(body=SMALL, headers=None): return Response(200, body, headers)


def ranges():
    return [Response(206, SMALL[i:i+4], {'Content-Range':f'bytes {i}-{i+3}/12',
                                      'Content-Length':'4'}) for i in (0,4,8)]


def metadata():
    release = dict(id=1234, tag_name=m.TAG, target_commitish=EXPECTED['source_commit'],
        draft=False, prerelease=False, html_url=f'https://github.com/{m.REPOSITORY}/releases/tag/{m.TAG}',
        published_at='SYNTHETIC-OFFLINE')
    return {'/releases/1234':copy.deepcopy(release),f'/releases/tags/{m.TAG}':copy.deepcopy(release),
        '/releases/latest':copy.deepcopy(release),f'/git/ref/tags/{m.TAG}':dict(object=dict(type='commit',sha=EXPECTED['source_commit'])),
        '/releases/1234/assets?per_page=100':[dict(id=a['id'],name=a['name'],state='uploaded',size=a['bytes'],
            digest='sha256:'+a['sha256'],browser_download_url=a['url']) for a in EXPECTED['assets']]}


class MetadataHTTP:
    def __init__(self, values): self.values=values
    def api(self, path): return self.values[path]


case('valid pinned manifest/prepared sums', load)
without_ci=copy.deepcopy(EXPECTED); without_ci.pop('ci_run_id')
case('optional CI run ID absent',lambda:load(without_ci))
for name, edit in [('repository',lambda x:x.update(repository='wrong/repo')),
    ('tag',lambda x:x.update(tag='v9.9.9')),('SHA',lambda x:x.update(source_commit='main')),
    ('releasebool',lambda x:x.update(release_id=True)),('assetbool',lambda x:x['assets'][0].update(id=True)),
    ('byteszero',lambda x:x['assets'][0].update(bytes=0)),
    ('duplicateID',lambda x:x['assets'][0].update(id=x['assets'][1]['id'])),
    ('duplicatename',lambda x:x['assets'][0].update(name=x['assets'][1]['name'])),
    ('URLquery',lambda x:x['assets'][0].update(url=x['assets'][0]['url']+'?secret=x')),
    ('shortdigest',lambda x:x['assets'][0].update(sha256='0'*63)),
    ('CIrunbool',lambda x:x.update(ci_run_id=True)),('CIrunstring',lambda x:x.update(ci_run_id='123'))]:
    value=copy.deepcopy(EXPECTED); edit(value)
    case('manifest rejects '+name,lambda value=value:load(value),True)
case('sum bytes mismatch',lambda:load(sums=SUMS+b'\n'),True)
case('complete200 no length',lambda:transfer([full()]))
case('complete200 length',lambda:transfer([full(headers={'Content-Length':'12'})]))
case('complete206',lambda:transfer(ranges()))
case('interruption retry rolls back',lambda:transfer([Response(200,SMALL,fault=True),full()],2))
case('clean EOF retry rolls back',lambda:transfer([full(SMALL[:3]),full()],2))

for name, responses in [
    ('shortEOF exhausted',[full(SMALL[:3])]),('oversize200',[full(SMALL+b'x')]),
    ('wronghash200',[full(b'x'*12)]),('wronglength',[full(headers={'Content-Length':'11'})]),
    ('invalidlength',[full(headers={'Content-Length':'-12'})]),
    ('encoding',[full(headers={'Content-Encoding':'gzip'})]),
    ('200withrange',[full(headers={'Content-Range':'bytes 0-11/12'})]),
    ('200afteroffset',[ranges()[0],full()]),('badstatus',[Response(204,b'')]),
    ('206missingrange',[Response(206,SMALL[:4])]),
    ('206wrongstart',[Response(206,SMALL[:4],{'Content-Range':'bytes 1-4/12'})]),
    ('206wrongend',[Response(206,SMALL[:3],{'Content-Range':'bytes 0-2/12'})]),
    ('206wrongtotal',[Response(206,SMALL[:4],{'Content-Range':'bytes 0-3/13'})]),
    ('206shortbody',[Response(206,SMALL[:3],{'Content-Range':'bytes 0-3/12'})]),
    ('206overbody',[Response(206,SMALL[:5],{'Content-Range':'bytes 0-3/12'})])]:
    case('download rejects '+name,lambda responses=responses:transfer(responses),True)
case('partial206 clean EOF retry rollback',lambda:transfer([ranges()[0],
    Response(206,SMALL[4:6],{'Content-Range':'bytes 4-7/12'}),*ranges()[1:]],2))
case('valid metadata mock',lambda:m.verify_metadata(MetadataHTTP(metadata()),EXPECTED))
for name, edit in [('latestID',lambda x:x['/releases/latest'].update(id=9)),
    ('branch target',lambda x:x['/releases/1234'].update(target_commitish='main')),
    ('draft',lambda x:x['/releases/1234'].update(draft=True)),
    ('prerelease',lambda x:x['/releases/latest'].update(prerelease=True)),
    ('tagSHA',lambda x:x[f'/git/ref/tags/{m.TAG}']['object'].update(sha='0'*40)),
    ('assetmissing',lambda x:x['/releases/1234/assets?per_page=100'].pop()),
    ('duplicateID',lambda x:x['/releases/1234/assets?per_page=100'][0].update(id=1002)),
    ('digest',lambda x:x['/releases/1234/assets?per_page=100'][0].update(digest='sha256:'+'0'*64)),
    ('URL',lambda x:x['/releases/1234/assets?per_page=100'][0].update(browser_download_url='https://evil.invalid'))]:
    value=metadata(); edit(value)
    case('metadata rejects '+name,lambda value=value:m.verify_metadata(MetadataHTTP(value),EXPECTED),True)
annotated=metadata(); annotated[f'/git/ref/tags/{m.TAG}']['object']=dict(type='tag',sha='1'*40)
annotated['/git/tags/'+'1'*40]=dict(object=dict(type='commit',sha=EXPECTED['source_commit']))
case('annotated tag resolves exact SHA',lambda:m.verify_metadata(MetadataHTTP(annotated),EXPECTED))


def redirect(url):
    records=[]
    result=m.SafeRedirect(records).redirect_request(urllib.request.Request('https://github.com/source'),
        None,302,'Found',{},url)
    assert result is not None and records==[dict(status=302,target_host=m.urllib.parse.urlsplit(url).hostname)]


for url in ['http://github.com/a','https://evil.invalid/a','https://githubusercontent.com/a',
            'https://u:p@github.com/a','https://github.com:444/a']:
    case('redirect rejects '+url,lambda url=url:redirect(url),True)


def allowed_redirect():
    records=[]
    m.SafeRedirect(records).redirect_request(urllib.request.Request('https://github.com/source'),None,
        302,'Found',{},'https://release-assets.githubusercontent.com/x?token=SYNTHETIC-SECRET')
    assert records==[dict(status=302,target_host='release-assets.githubusercontent.com')]
    assert 'SYNTHETIC-SECRET' not in json.dumps(records)


case('allowed redirect retains host only',allowed_redirect)


def metadata_transport(responses):
    client=object.__new__(m.AnonymousHTTP)
    client.attempts=1; client.metadata_requests=[]
    client.open=lambda *a,**k:responses.pop(0)
    return client.api('/synthetic')


case('anonymous metadata transport200',lambda:metadata_transport([Response(200,b'{"ok":true}')]))
case('metadata transport rejects206',lambda:metadata_transport([Response(206,b'{}')]),True)
case('metadata transport rejects encoding',lambda:metadata_transport([Response(200,b'{}',{'Content-Encoding':'gzip'})]),True)
case('metadata transport rejects oversized',lambda:metadata_transport([Response(200,b'x'*(m.MAX_METADATA+1))]),True)
case('metadata transport rejects invalidJSON',lambda:metadata_transport([Response(200,b'not json')]),True)
for error in [ValueError('SYNTHETIC-SECRET'),urllib.error.URLError('SYNTHETIC-SECRET'),
              urllib.error.HTTPError('https://signed/?secret=x',403,'SYNTHETIC-SECRET',{},None)]:
    case('exception redaction '+type(error).__name__,lambda error=error:
        (_ for _ in ()).throw(AssertionError()) if 'SECRET' in m.safe_error(error) or 'https:' in m.safe_error(error) else None)


class CaptureOpener:
    def open(self,request,timeout):
        self.request=request
        return full()


client=object.__new__(m.AnonymousHTTP); client.opener=CaptureOpener()
client.open('https://github.com/example')
assert 'verification=' in client.opener.request.full_url
assert not any(k.lower() in ('authorization','cookie','proxy-authorization') for k,v in client.opener.request.header_items())
for key in ('Authorization','Cookie','Proxy-Authorization','Cookie2'):
    case('anonymous rejects '+key,lambda key=key:client.open('https://github.com/x',{key:'SYNTHETIC-SECRET'}),True)


ORIGINAL_HTTP=m.AnonymousHTTP
class FullHTTP:
    def __init__(self,attempts): self.attempts=attempts; self.redirects=[]; self.metadata_requests=[]
    def api(self,path):
        self.metadata_requests.append(dict(path=path))
        return metadata()[path]
    def open(self,url,headers=None): return full(PAYLOADS[url.rsplit('/',1)[1]])


def main_run(factory=FullHTTP,existing=False):
    p=fixture(); output=p/'SYNTHETIC-downloads'
    if existing:
        output.mkdir(); (output/'sentinel').write_text('untouched')
    m.AnonymousHTTP=factory
    sys.argv=['offline-audit','--manifest',str(p/'expected.json'),'--prepared-sums',str(p/'SHA256SUMS'),
              '--output-dir',str(output),'--attempts','2']
    with contextlib.redirect_stdout(io.StringIO()): code=m.main()
    report=json.loads((output/'public-verification.json').read_text())
    return code,report,output


def full_main():
    code,r,p=main_run()
    assert code==0 and r['status']=='passed' and len(r['public_assets'])==5
    assert r['checksum_file_byte_equal_to_prepared'] and r['post_download_metadata_rechecked']
    assert not r['application_execution'] and not r['downloads_authenticated']


def bootstrap_failure():
    def broken(attempts): raise RuntimeError('https://signed.invalid/?token=SYNTHETIC-SECRET')
    code,r,p=main_run(broken)
    assert code==1 and r['status']=='failed' and r['metadata_requests']==[]
    assert r['error']=='RuntimeError' and 'SYNTHETIC-SECRET' not in json.dumps(r)


case('complete synthetic main pre/post API and five downloads',full_main)
case('initialization failure writes redacted failed report',bootstrap_failure)
case('existing directory refused',lambda:main_run(existing=True),FileExistsError)
m.AnonymousHTTP=ORIGINAL_HTTP
AFTER=hashlib.sha256(HELPER.read_bytes()).hexdigest(); assert SOURCE_HASH==AFTER
hashes=json.loads((ROOT/'public-verifier-audit-hashes.json').read_text())
hashes.update(after_sha256=AFTER,after_bytes=HELPER.stat().st_size)
(ROOT/'public-verifier-audit-hashes.json').write_text(json.dumps(hashes,indent=2)+'\n')
report=dict(scope='OFFLINE SYNTHETIC/MOCKED ONLY. No public release/download verification.',
    network_forbidden=True,application_execution=False,helper_sha256=AFTER,
    helper_unchanged_during_audit=True,work_directory=str(WORK),
    cases=CASES,passed=len(CASES),failed=0,
    corrections=['Positive integer optional ci_run_id validation',
                 'HTTP initialization inside failed-report guard',
                 'Clean premature EOF retries with seek/truncate rollback'])
(ROOT/'public-verifier-offline-audit.json').write_text(json.dumps(report,indent=2)+'\n')
print(json.dumps(dict(passed=len(CASES),failed=0,helper_sha256=AFTER,public_verification=False)))
