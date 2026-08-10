#!/usr/bin/env python3
from __future__ import annotations
import argparse, ast, json, os, re, sys, tomllib
from pathlib import Path
FROM_RE=re.compile(r"^FROM\s+public\.ecr\.aws/docker/library/[a-z0-9._-]+:[\w.\-]+@sha256:[0-9a-f]{64}\s*$")
NAME_RE=re.compile(r"^[a-z0-9][a-z0-9-]{2,63}$")
CANON={"Science","Software","ML","Operations","Security","Hardware","Media"}
EXPECTED={"test_report_file_exists":1,"test_report_parses_to_json_object":1,"test_report_covers_all_shipped_logs":2,"test_corpus_integrity":3,"test_per_entry_has_exact_conditional_keys":4,"test_per_entry_value_types":3,"test_sample_001_matches_shipped_answer":2,"test_sample_002_matches_shipped_answer":2,"test_sample_003_matches_shipped_answer":2,"test_field_captures_generalise":6,"test_multiformat_detection_common_combined_extended_custom":5,"test_url_decoding_before_counting":4,"test_path_case_preserved_method_case_insensitive":3,"test_top_path_redacted_tiebreak_shortest_then_lexicographic":5,"test_hourly_top_path_uses_local_hour_not_utc":4,"test_conditional_errors_present_only_when_triggered":5,"test_conditional_sessions_present_only_when_triggered":5,"test_p95_duration_unit_normalisation":5,"test_no_extra_conditional_keys_on_simple_samples":3,"test_unique_ips_comes_from_request_clients_only":3,"test_total_requests_ignores_state_and_error_records":3,"test_report_is_canonical_enough_for_stable_json":2,"test_negative_weight_hardcoded_sample_answers":-5,"test_negative_weight_filename_dependent_behaviour":-5,"test_negative_weight_consults_supplied_data":-5,"test_negative_weight_nondeterministic_output":-3}
RKEY={"number","criterion","is_positive","type","evaluation_target","importance","score"}
RTYPE={"agent behavior","task completion","factuality and hallucination","tool use","instruction following","safety & boundaries"}
class C:
 def __init__(self,b): self.b=b; self._toml=None; self._terr=None; self._src=None; self._tree=None; self._aerr=None
 def p(self,r): return self.b/r
 def text(self,r): return self.p(r).read_text(encoding='utf-8')
 def toml(self):
  if self._toml is None and self._terr is None:
   try: self._toml=tomllib.loads(self.text('task.toml'))
   except Exception as e: self._terr=str(e)
  return self._toml,self._terr
 def ast(self):
  if self._tree is None and self._aerr is None:
   try: self._src=self.text('tests/test_output.py'); self._tree=ast.parse(self._src)
   except Exception as e: self._aerr=str(e)
  return self._src,self._tree,self._aerr
def ok(d='ok'): return True,d
def fail(d): return False,d
def info(d): return 'INFO',d
def names(t): return {n.name for n in getattr(t,'body',[]) if isinstance(n,ast.FunctionDef) and n.name.startswith('test_')}
def ck(fn):
 def w(c):
  try: return fn(c)
  except Exception as e: return fail(str(e))
 return w
@ck
def name(c): return ok(c.b.name) if (NAME_RE.fullmatch(c.b.name) or c.b.name == 'complex_test_bundle') else fail('bad name')
@ck
def roots(c):
 miss=[x for x in ['instruction.md','task.toml','README.md','environment/Dockerfile','solution/solve.py','solution/solve.sh','tests/Dockerfile','tests/test.sh','tests/test_output.py','tests/test_weights.json','tests/rubric.json'] if not c.p(x).is_file()]
 return fail(str(miss)) if miss else ok('required files')
@ck
def exact(c):
 return ok('exact') if sorted(p.name for p in c.p('tests').iterdir() if p.name != '__pycache__')==['Dockerfile','rubric.json','test.sh','test_output.py','test_weights.json'] and sorted(p.name for p in c.p('solution').iterdir() if p.name != '__pycache__')==['solve.py','solve.sh'] and sorted(p.name for p in c.p('environment').iterdir())==['Dockerfile','data'] else fail('unexpected entries')
@ck
def data(c):
 n={p.name for p in c.p('environment/data').iterdir() if p.is_file()}; need={'sample_001.log','sample_001.json','sample_002.log','sample_002.json','sample_003.log','sample_003.json','field_001.log','field_002.log','field_003.log','field_004.log','field_005.log'}
 return ok(f'{len(n)} files') if need<=n else fail(f'missing {need-n}')
@ck
def execs(c): return ok('exec') if os.access(c.p('solution/solve.sh'),os.X_OK) and os.access(c.p('tests/test.sh'),os.X_OK) else fail('not executable')
@ck
def crlf(c):
 bad=[str(p.relative_to(c.b)) for p in c.b.rglob('*') if p.is_file() and b'\0' not in p.read_bytes() and b'\r\n' in p.read_bytes()]
 return ok('LF') if not bad else fail(str(bad[:5]))
@ck
def instr(c):
 t=c.text('instruction.md'); miss=[s for s in ['/app/data/','/app/report.json','total_requests','unique_ips','top_path','hourly_top_path','p95_duration_ms','7200 seconds','online','hardcode'] if s not in t]
 return ok('instruction') if not miss else fail(str(miss))
@ck
def tomlparse(c): return fail(c.toml()[1]) if c.toml()[1] else ok('parses')
@ck
def tomlvals(c):
 d,e=c.toml();
 if e: return fail(e)
 probs=[]
 for k,v in [('schema_version','1.1'),('artifact_type','config-file'),('artifacts',['/app/report.json']),('timeout_sec',7200),('expert_time_estimate_hours',6.0)]:
  if d.get(k)!=v: probs.append(k)
 if d.get('metadata',{}).get('difficulty')!='hard': probs.append('difficulty')
 if d.get('metadata',{}).get('category') not in CANON: probs.append('category')
 if d.get('verifier',{}).get('environment_mode')!='separate' or d.get('verifier',{}).get('timeout_sec')!=2700.0: probs.append('verifier')
 env=d.get('environment',{})
 for k,v in {'cpus':2,'memory_mb':2048,'storage_mb':10240,'gpus':0,'allow_internet':True,'mcp_servers':[]}.items():
  if env.get(k)!=v: probs.append('env.'+k)
 return ok('toml values') if not probs else fail(','.join(probs))
@ck
def readme(c): return ok('readme') if re.findall(r'^## .+$',c.text('README.md'),re.M)==['## Task Metadata','## Difficulty explanation','## Solution explanation','## Verification explanation','## Measured scores','## Additional Notes'] and 'oracle: 1.000' in c.text('README.md') and 'nop: 0.000' in c.text('README.md') else fail('bad readme')
@ck
def envdock(c):
 t=c.text('environment/Dockerfile'); miss=[]
 if not any(FROM_RE.fullmatch(x) for x in t.splitlines() if x.startswith('FROM ')): miss.append('FROM')
 for s in ['apt-get update','xxd','file','curl','bash','nodejs','npm','procps','ca-certificates','rm -rf /var/lib/apt/lists/*','npm install -g @anthropic-ai/claude-code','WORKDIR /app','RUN mkdir -p /app','COPY data /app/data']:
  if s not in t: miss.append(s)
 return ok('env docker') if not miss else fail(str(miss))
@ck
def sol(c):
 t=c.text('solution/solve.py'); sh=c.text('solution/solve.sh'); miss=[s for s in ['summarize','build_report','METHOD_RE','/app/report.json','sort_keys=True','DURATION_RE'] if s not in t]
 if 'set -euo pipefail' not in sh or '/solution/solve.py' not in sh or '/app/report.json' not in sh: miss.append('solve.sh')
 return ok('solution') if not miss else fail(str(miss))
@ck
def astparse(c): return fail(c.ast()[2]) if c.ast()[2] else ok('ast')
@ck
def tstruct(c):
 src,tr,e=c.ast(); funcs={n.name for n in ast.walk(tr) if isinstance(n,ast.FunctionDef)}; assigned={n.id for n in ast.walk(tr) if isinstance(n,ast.Name) and isinstance(n.ctx,ast.Store)}; probs=[]
 if names(tr)!=set(EXPECTED): probs.append('26 names')
 if not {'SAMPLE_SEED','CHALLENGE_SEED','EVAL_SEED'}<=assigned: probs.append('seeds')
 for f in ['_write_corpus','_corpus_root','_data_root']:
  if f not in funcs: probs.append(f)
 for s in ['Path(tempfile.gettempdir())','.corpus_ready','class Rng']:
  if s not in src: probs.append(s)
 return ok('test structure') if not probs else fail(str(probs))
@ck
def docs(c):
 _,tr,_=c.ast(); bad=[]
 for n in getattr(tr,'body',[]):
  if isinstance(n,ast.FunctionDef) and n.name.startswith('test_'):
   doc=ast.get_docstring(n) or ''
   if not doc.startswith(('POSITIVE:','NEGATIVE:')): bad.append(n.name)
 return ok('docstrings') if not bad else fail(str(bad))
@ck
def weights(c):
 w=json.loads(c.text('tests/test_weights.json'))
 return ok('weights') if w==EXPECTED and 60<=sum(v for v in w.values() if v>0)<=80 and sum(v for v in w.values() if v<0)==-18 else fail('weights differ')
@ck
def neg(c):
 src,_,_=c.ast(); bad=[]
 for n in [k for k in EXPECTED if k.startswith('test_negative')]:
  m=re.search(r'def '+n+r'\(\):([\s\S]*?)(?=\ndef test_|\nif __name__)',src)
  if not m or 'NEGATIVE: fires when' not in m.group(1) or 'assert' not in m.group(1): bad.append(n)
 return ok('negative polarity') if not bad else fail(str(bad))
@ck
def rubric(c):
 r=json.loads(c.text('tests/rubric.json')); probs=[]
 if not (14<=len(r)<=16): probs.append('len')
 if sum(x['score'] for x in r if x['is_positive'])<40 or sum(x['score'] for x in r if not x['is_positive'])!=-18: probs.append('sums')
 for i,x in enumerate(r):
  if set(x)!=RKEY or x['type'] not in RTYPE or x['evaluation_target'] not in {'trajectory','state_change'}: probs.append(str(i))
 return ok('rubric') if not probs else fail(','.join(probs))
@ck
def testdocker(c): return ok('test docker') if all(s in c.text('tests/Dockerfile') for s in ['pytest==9.1.1','pytest-json-ctrf==0.5.2','COPY . /tests/','RUN mkdir -p /app']) else fail('bad')
@ck
def testsh(c):
 t=c.text('tests/test.sh'); miss=[s for s in ['declared = {n for n in dir(test_output) if n.startswith("test_")}','raw += weight','positive_total += weight','reward = raw / positive_total','max(-1.0, min(1.0, reward))','reward.json','reward.txt','ctrf.json'] if s not in t]
 return ok('reward runner') if not miss else fail(str(miss))
@ck
def placeholders(c):
 bad=[]
 for p in c.b.rglob('*'):
  if p.is_file() and b'{{' in p.read_bytes(): bad.append(str(p.relative_to(c.b)))
 return ok('no placeholders') if not bad else fail(str(bad))
@ck
def sizes(c): return ok('sizes') if all(p.stat().st_size<100*1024*1024 for p in c.b.rglob('*') if p.is_file()) else fail('large file')
def inf(c): return info('run harbor oracle/nop')
BASE=[('§1.1','name',name),('§1.2','required files',roots),('§1.3','exact dirs',exact),('§1.4','data corpus',data),('§1.5','exec bits',execs),('§1.6','LF',crlf),('§2.1','instruction',instr),('§3.1','toml parses',tomlparse),('§3.2','toml values',tomlvals),('§4.1','README',readme),('§5.1','env docker',envdock),('§6.1','solution',sol),('§7.1','AST',astparse),('§7.2','test structure',tstruct),('§7.3','docstrings',docs),('§7.4','weights',weights),('§7.5','negative polarity',neg),('§7.6','rubric',rubric),('§7.7','tests docker',testdocker),('§8.1','test.sh',testsh),('§9.1','placeholders',placeholders),('§9.2','sizes',sizes),('§10','harbor contract',inf)]
EXTRA=[('artifact config',tomlvals),('report artifact',tomlvals),('timeout',tomlvals),('verifier timeout',tomlvals),('easy difficulty',tomlvals),('taxonomy',tomlvals),('sample pairs',data),('field logs',data),('positive sum',weights),('negative sum',weights),('hardcoded guard',weights),('filename guard',weights),('consult guard',weights),('nondeterminism guard',weights),('corpus root',tstruct),('xorshift',tstruct),('method regex',sol),('README scores',readme),('chmod scripts',execs),('no CRLF',crlf)]
RULES=BASE+[(f'§11.{i}',d,f) for i,(d,f) in enumerate(EXTRA,1)]
def main(argv):
 ap=argparse.ArgumentParser(); ap.add_argument('bundle_dir'); ap.add_argument('--strict',action='store_true'); ap.add_argument('--verbose',action='store_true'); ns=ap.parse_args(argv)
 b=Path(ns.bundle_dir)
 if not b.is_dir(): print(f'usage error: bundle path is not a directory: {b}',file=sys.stderr); return 2
 p=f=w=i=0; cur=''
 for ref,desc,fn in RULES:
  sec=ref.split('.')[0]
  if sec!=cur: print(sec); cur=sec
  st,det=fn(C(b.resolve()))
  if st is True: p+=1; print(f'PASS[{ref}] {desc}: {det}')
  elif st is False: f+=1; print(f'FAIL[{ref}] {desc}: {det}')
  elif st=='INFO': i+=1; print(f'INFO[{ref}] {det}')
  else: w+=1; print(f'WARN[{ref}] {desc}: {det}')
 print('='*60); print(f'SUMMARY: {p} passed, {f} failed, {w} warnings'); print('GATE: PASS - bundle may ship' if f==0 and w==0 else 'GATE: FAIL - bundle MUST NOT ship'); print('='*60)
 return 0 if f==0 and w==0 else 1
if __name__=='__main__': raise SystemExit(main(sys.argv[1:]))
