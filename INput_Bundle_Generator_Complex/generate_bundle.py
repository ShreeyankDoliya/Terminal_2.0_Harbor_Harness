#!/usr/bin/env python3
"""Generate Harbor-compatible log-parser input bundles from templates/."""
from __future__ import annotations
import argparse, hashlib, json, os, random, re, secrets, shutil, stat, sys
from pathlib import Path
ROOT = Path(__file__).resolve().parent
TEMPLATES = ROOT / "templates"
NAME_RE = re.compile(r"^[a-z0-9][a-z0-9-]{2,63}$")
TAG_RE = re.compile(r"^[A-Z][A-Z0-9]{2,7}$")
EXT_RE = re.compile(r"^\.[a-z0-9]{2,8}$")
CATEGORIES = {'software-engineering': ('Software', 'Systems', ['APACHE', 'NGINX', 'AUDIT', 'TRACE'], ['log', 'access', 'trace']), 'system-admin': ('Operations', 'Sysadmin', ['SYSLOG', 'CRON', 'AUTH', 'DAEMON'], ['log', 'out', 'trace']), 'data-science': ('ML', 'Evaluation', ['EVENT', 'METRIC', 'BATCH', 'SIGNAL'], ['log', 'evt', 'jsonl']), 'security': ('Security', 'Detection', ['AUTH', 'VAULT', 'ALERT', 'PROXY'], ['log', 'audit', 'evt']), 'scientific-computing': ('Science', 'Instrumentation', ['LABLOG', 'SENSOR', 'FIELD', 'RUNLOG'], ['log', 'dat', 'evt']), 'file-operations': ('Software', 'Systems', ['FSLOG', 'AUDIT', 'SYNC', 'INDEX'], ['log', 'evt', 'trace']), 'debugging': ('Software', 'Diagnostics', ['TRACE', 'DEBUG', 'CRASH', 'STACK'], ['log', 'trace', 'out']), 'data-processing': ('Software', 'Data engineering', ['ETLLOG', 'PIPE', 'QUEUE', 'INGEST'], ['log', 'evt', 'jsonl']), 'model-training': ('ML', 'Training', ['TRAIN', 'EPOCH', 'GRAD', 'CKPT'], ['log', 'evt', 'jsonl']), 'mathematics': ('Science', 'Math', ['PROOF', 'SOLVE', 'LEMMA', 'COUNT'], ['log', 'txt', 'evt']), 'machine-learning': ('ML', 'Inference', ['INFER', 'PRED', 'MODEL', 'SERVE'], ['log', 'evt', 'jsonl']), 'games': ('Software', 'Algorithms', ['GAME', 'MATCH', 'TURN', 'REPLAY'], ['log', 'evt', 'txt']), 'video-processing': ('Media', 'Processing', ['VIDEO', 'FRAME', 'STREAM', 'ENCODE'], ['log', 'evt', 'trace']), 'data-querying': ('Software', 'Databases', ['QUERY', 'SQLLOG', 'INDEX', 'TXN'], ['log', 'sql', 'evt']), 'optimization': ('Software', 'Algorithms', ['SCHED', 'ALLOC', 'PLAN', 'SOLVE'], ['log', 'evt', 'trace']), 'personal-assistant': ('Operations', 'Productivity', ['TODO', 'CAL', 'NOTE', 'REMIND'], ['log', 'txt', 'evt'])}
ADJ = "amber arctic azure brisk clever crisp deft eager fluent hidden lucid nimble rapid slate sturdy swift valid vivid".split()
NOUN = "atlas beacon harbor ledger parser report signal trace vector window".split()
TEXT_SUFFIXES = {".md", ".py", ".sh", ".toml", ".json", ".txt", ".yaml", ".yml"}
def die(msg, code=2):
    print(f"[generate_bundle] ERROR: {msg}", file=sys.stderr); raise SystemExit(code)
def derive(seed:int, label:str)->int:
    return int.from_bytes(hashlib.blake2b(f"{seed}:{label}".encode(), digest_size=8).digest(), "big") & ((1<<63)-1)
def guid(seed:int)->str:
    h=hashlib.blake2b(f"{seed}:harbor-canary".encode(), digest_size=16).hexdigest(); return f"{h[:8]}-{h[8:12]}-{h[12:16]}-{h[16:20]}-{h[20:32]}"
def kw_array(raw): return "[" + ", ".join(json.dumps(x.strip()) for x in raw.split(',') if x.strip()) + "]"
def auto_name(rng, cat, seed): return f"{cat}-{rng.choice(ADJ)}-{rng.choice(NOUN)}-{seed & 0xffffff:06x}"
def title(name): return " ".join(x.capitalize() for x in name.split('-'))
def resolve(a):
    if a.seed is None:
        a.seed=secrets.randbits(63); print(f"[generate_bundle] seed={a.seed} (auto)")
    rng=random.Random(a.seed)
    if a.random or a.category is None: a.category=rng.choice(sorted(CATEGORIES))
    if a.category not in CATEGORIES: die(f"unknown category {a.category!r}")
    _, _, tags, exts = CATEGORIES[a.category]
    if a.format_tag is None: a.format_tag=rng.choice(tags)
    if a.format_ext is None: a.format_ext='.'+rng.choice(exts)
    if a.name is None: a.name=auto_name(rng,a.category,a.seed)
    if a.title is None: a.title=title(a.name)
    if a.description is None: a.description=f"Parse {a.format_tag} access-style logs and emit /app/report.json with per-file request counts, unique first tokens, and first-seen top paths."
    if a.keywords is None: a.keywords="log-parsing,text-processing,json-output,python,harbor"
    return a
def validate(a):
    if not NAME_RE.fullmatch(a.name): die(f"bad --name {a.name!r}")
    if not TAG_RE.fullmatch(a.format_tag): die(f"bad --format-tag {a.format_tag!r}")
    if not EXT_RE.fullmatch(a.format_ext): die(f"bad --format-ext {a.format_ext!r}")
def subs(a):
    can, sub, _, _ = CATEGORIES[a.category]; ext=a.format_ext.lstrip('.')
    kws=[x.strip() for x in a.keywords.split(',') if x.strip()]
    return {"{{BUNDLE_NAME}}":a.name,"{{BUNDLE_TITLE}}":a.title,"{{FORMAT_TAG}}":a.format_tag,"{{FORMAT_EXT}}":ext,"{{TASK_DESCRIPTION}}":a.description,"{{TASK_KEYWORDS}}":kw_array(a.keywords),"{{TASK_KEYWORDS_README}}":", ".join(kws),"{{CATEGORY_CANONICAL}}":can,"{{SUBCATEGORY}}":sub,"{{CATEGORY_HUMAN}}":a.category,"{{SEED_HEX}}":f"{a.seed:016x}","{{SAMPLE_SEED}}":str(derive(a.seed,'sample')),"{{CHALLENGE_SEED}}":str(derive(a.seed,'challenge')),"{{EVAL_SEED}}":str(derive(a.seed,'eval')),"{{HARBOR_CANARY_GUID}}":guid(a.seed)}
def is_text(p): return p.name=='Dockerfile' or p.suffix.lower() in TEXT_SUFFIXES
def apply(s, mp):
    for k,v in mp.items(): s=s.replace(k,v)
    return s
def chmodx(p):
    if p.exists(): p.chmod(p.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
def walk():
    for dp,dn,fn in os.walk(TEMPLATES):
        dn[:] = [d for d in dn if d not in {'__pycache__','.pytest_cache'}]
        for f in fn:
            if not f.endswith(('.pyc','.pyo')): yield Path(dp)/f
def scaffold(a):
    a=resolve(a); validate(a)
    if not TEMPLATES.is_dir(): die('templates/ missing')
    target=Path(a.out).expanduser().resolve()
    if target.exists():
        if not a.force: die(f"target {target} exists; use --force", 1)
        shutil.rmtree(target)
    target.mkdir(parents=True)
    mp=subs(a)
    for src in walk():
        rel=src.relative_to(TEMPLATES); out_rel=Path(*[apply(part,mp) for part in rel.parts]); dst=target/out_rel; dst.parent.mkdir(parents=True, exist_ok=True)
        if is_text(src): dst.write_text(apply(src.read_text(encoding='utf-8'),mp), encoding='utf-8', newline='\n')
        else: shutil.copy2(src,dst)
        if src.stat().st_mode & 0o111: chmodx(dst)
    chmodx(target/'solution/solve.sh'); chmodx(target/'tests/test.sh')
    unresolved=[]
    for p in target.rglob('*'):
        if p.is_file() and is_text(p) and '{{' in p.read_text(errors='ignore'): unresolved.append(str(p.relative_to(target)))
    if unresolved: die(f"unresolved placeholders in {unresolved}")
    return target,a
def parser():
    p=argparse.ArgumentParser(description='Scaffold a log-parser Harbor input bundle')
    p.add_argument('--out', required=True); p.add_argument('--category', choices=sorted(CATEGORIES), default=None); p.add_argument('--seed', type=int); p.add_argument('--random', action='store_true')
    p.add_argument('--name'); p.add_argument('--title'); p.add_argument('--format-tag'); p.add_argument('--format-ext'); p.add_argument('--description'); p.add_argument('--keywords'); p.add_argument('--force', action='store_true')
    return p
def main(argv=None):
    t,a=scaffold(parser().parse_args(argv)); print(f"[generate_bundle] scaffolded: {t}"); print(f"[generate_bundle] name: {a.name}"); print(f"[generate_bundle] category: {a.category}"); print(f"[generate_bundle] tag: {a.format_tag} ext: {a.format_ext}"); print(f"[generate_bundle] seed: {a.seed}"); return 0
if __name__=='__main__': raise SystemExit(main())
