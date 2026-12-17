#!/usr/bin/env python3
"""Settle a Serra Alta green coffee extract and write the nine reports."""
import csv
import json
import os
import re
import sys
from datetime import date, datetime, timedelta, timezone
from fractions import Fraction
from itertools import combinations

INT_RE = re.compile(r'^-?[0-9]+$')
SCORE_RE = re.compile(r'^-?[0-9]+\.[0-9][0-9]$')
INSTANT_RE = re.compile(r'^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z$')
DATE_RE = re.compile(r'^[0-9]{4}-[0-9]{2}-[0-9]{2}$')

REPORTS = ['data_quality.json', 'policy_audit.json', 'region_East.json', 'region_North.json',
           'region_South.json', 'region_West.json', 'segment_commercial.json',
           'segment_public.json', 'summary.json']
LAYOUT_REGIONS = ['North', 'South', 'West', 'East']
SEGMENTS = ['commercial', 'public']
SPECIES = ('arabica', 'robusta')
ATTRS = ['fragrance', 'flavor', 'aftertaste', 'acidity', 'body', 'balance', 'uniformity', 'overall']
SOLUTION_CAP = 20000
MAX_REVISIONS = 2


class Unsettled(Exception):
    pass


def rhu(fr):
    """Round a Fraction to the nearest integer, exact halves to the greater value."""
    return (fr.numerator * 2 + fr.denominator) // (2 * fr.denominator)


# ---------------------------------------------------------------- parsing

def read_csv(d, name, required):
    path = os.path.join(d, name + '.csv')
    if not os.path.isfile(path):
        raise Unsettled('missing ' + name)
    with open(path, 'r', encoding='utf-8') as fh:
        rows = list(csv.reader(fh))
    if not rows:
        raise Unsettled('empty ' + name)
    hdr = rows[0]
    for col in required:
        if col not in hdr:
            raise Unsettled('column %s missing in %s' % (col, name))
    out = []
    for r in rows[1:]:
        if not r or (len(r) == 1 and r[0] == ''):
            continue
        if len(r) != len(hdr):
            raise Unsettled('bad row in ' + name)
        out.append(dict(zip(hdr, r)))
    return out


def read_json(d, name, required):
    path = os.path.join(d, name + '.json')
    if not os.path.isfile(path):
        raise Unsettled('missing ' + name)
    try:
        with open(path, 'r', encoding='utf-8') as fh:
            obj = json.load(fh)
    except ValueError:
        raise Unsettled('bad json ' + name)
    if not isinstance(obj, dict):
        raise Unsettled('bad json ' + name)
    for k in required:
        if k not in obj:
            raise Unsettled('key %s missing in %s' % (k, name))
    return obj


def p_int(v):
    if not isinstance(v, str) or not INT_RE.match(v):
        raise Unsettled('bad integer %r' % (v,))
    return int(v)


def p_jint(v):
    if isinstance(v, bool) or not isinstance(v, int):
        raise Unsettled('bad integer %r' % (v,))
    return v


def p_pos(v):
    n = p_int(v)
    if n <= 0:
        raise Unsettled('not positive')
    return n


def p_score(v):
    if not isinstance(v, str) or not SCORE_RE.match(v):
        raise Unsettled('bad score %r' % (v,))
    neg = v.startswith('-')
    whole, frac = v.lstrip('-').split('.')
    n = int(whole) * 100 + int(frac)
    return -n if neg else n


def p_instant(v):
    if not isinstance(v, str) or not INSTANT_RE.match(v):
        raise Unsettled('bad instant %r' % (v,))
    try:
        return datetime.strptime(v, '%Y-%m-%dT%H:%M:%SZ').replace(tzinfo=timezone.utc)
    except ValueError:
        raise Unsettled('bad instant %r' % (v,))


def p_date(v):
    if not isinstance(v, str) or not DATE_RE.match(v):
        raise Unsettled('bad date %r' % (v,))
    try:
        return date(int(v[0:4]), int(v[5:7]), int(v[8:10]))
    except ValueError:
        raise Unsettled('bad date %r' % (v,))


def p_enum(v, allowed):
    if v not in allowed:
        raise Unsettled('bad value %r' % (v,))
    return v


def p_jstr(v):
    if not isinstance(v, str):
        raise Unsettled('bad string')
    return v


def fmt_score(centi):
    sign = '-' if centi < 0 else ''
    a = abs(centi)
    return '%s%d.%02d' % (sign, a // 100, a % 100)


# ---------------------------------------------------------------- extract

class Extract(object):
    def __init__(self, d):
        self.load(d)

    def load(self, d):
        self.bag_types = {}
        for r in read_csv(d, 'bag_types', ['bag_type', 'tare_g']):
            self.bag_types[r['bag_type']] = p_int(r['tare_g'])

        self.price_classes = {}
        for r in read_csv(d, 'price_classes', ['price_class', 'minor_exponent']):
            self.price_classes[r['price_class']] = p_int(r['minor_exponent'])

        ct = read_json(d, 'civil_time', ['standard_offset_minutes', 'summer_offset_minutes',
                                         'summer_from_utc', 'summer_to_utc'])
        self.std_off = p_jint(ct['standard_offset_minutes'])
        self.sum_off = p_jint(ct['summer_offset_minutes'])
        self.sum_from = p_instant(p_jstr(ct['summer_from_utc']))
        self.sum_to = p_instant(p_jstr(ct['summer_to_utc']))

        th = read_json(d, 'thresholds', ['min_sheets'])
        self.min_sheets = p_jint(th['min_sheets'])

        st = read_json(d, 'settlement_terms', ['moisture_max_pm', 'moisture_penalty_cents_per_bag_pm',
                                               'certification_premium_minor', 'certification_premium_class',
                                               'standard_recovery_bps', 'prefinance_recovery_bps',
                                               'cycle_cap_cents'])
        self.moisture_max = p_jint(st['moisture_max_pm'])
        self.moisture_pen = p_jint(st['moisture_penalty_cents_per_bag_pm'])
        self.prem_minor = p_jint(st['certification_premium_minor'])
        self.prem_class = p_jstr(st['certification_premium_class'])
        self.std_bps = p_jint(st['standard_recovery_bps'])
        self.pre_bps = p_jint(st['prefinance_recovery_bps'])
        self.cycle_cap = p_jint(st['cycle_cap_cents'])
        if self.prem_class not in self.price_classes:
            raise Unsettled('premium class unknown')

        self.cycles = []
        for r in read_csv(d, 'cycles', ['cycle', 'start_date', 'end_date']):
            self.cycles.append((p_int(r['cycle']), p_date(r['start_date']), p_date(r['end_date'])))
        self.cycles.sort()
        self.cycle_order = [c[0] for c in self.cycles]
        self.cycle_pos = {c: i for i, c in enumerate(self.cycle_order)}

        self.regions = {}
        for r in read_csv(d, 'regions', ['region', 'value_alert_cents']):
            self.regions[r['region']] = p_int(r['value_alert_cents'])
        for reg in LAYOUT_REGIONS:
            if reg not in self.regions:
                raise Unsettled('region missing ' + reg)

        self.coops = {}
        for r in read_csv(d, 'cooperatives', ['cooperative', 'region', 'mode', 'opening_advance_cents']):
            mode = p_int(r['mode'])
            if mode < 0 or mode > 3:
                raise Unsettled('bad mode')
            if r['region'] not in self.regions:
                raise Unsettled('unknown region')
            self.coops[r['cooperative']] = {
                'cooperative': r['cooperative'], 'region': r['region'], 'mode': mode,
                'opening': p_int(r['opening_advance_cents'])}

        self.forms = {}
        for r in read_csv(d, 'score_forms', ['class', 'species', 'base_centi', 'taint_centi', 'fault_centi']
                          + ['w_' + a for a in ATTRS]):
            f = {'species': p_enum(r['species'], SPECIES), 'base': p_int(r['base_centi']),
                 'taint': p_int(r['taint_centi']), 'fault': p_int(r['fault_centi'])}
            for a in ATTRS:
                f['w_' + a] = p_int(r['w_' + a])
            self.forms[r['class']] = f

        self.cuppers = {}
        for r in read_csv(d, 'cuppers', ['cupper', 'class']):
            if r['class'] not in self.forms:
                raise Unsettled('unknown class')
            self.cuppers[r['cupper']] = r['class']

        self.labs = {}
        for r in read_csv(d, 'labs', ['lab', 'head_cupper']):
            if r['head_cupper'] not in self.cuppers:
                raise Unsettled('unknown head cupper')
            self.labs[r['lab']] = r['head_cupper']
        self.heads = set(self.labs.values())

        self.codes = {}
        for r in read_csv(d, 'cupper_codes', ['code', 'cupper', 'valid_from_utc', 'valid_to_utc']):
            if r['cupper'] not in self.cuppers:
                raise Unsettled('unknown cupper of code')
            self.codes.setdefault(r['code'], []).append(
                (p_instant(r['valid_from_utc']),
                 p_instant(r['valid_to_utc']) if r['valid_to_utc'] != '' else None,
                 r['cupper']))

        self.lab_assign = {}
        for r in read_csv(d, 'lab_assignments', ['cupper', 'lab', 'from_utc', 'to_utc']):
            self.lab_assign.setdefault(r['cupper'], []).append(
                (p_instant(r['from_utc']), p_instant(r['to_utc']) if r['to_utc'] != '' else None, r['lab']))

        self.licences = {}
        for r in read_csv(d, 'licences', ['cupper', 'valid_from_utc', 'valid_to_utc']):
            self.licences.setdefault(r['cupper'], []).append(
                (p_instant(r['valid_from_utc']), p_instant(r['valid_to_utc'])))

        for r in read_csv(d, 'calibration_register', ['subject', 'kind', 'correction', 'adopted']):
            p_enum(r['kind'], ('personal', 'laboratory'))
            p_score(r['correction'])
            p_date(r['adopted'])

        self.grade_bands = {}
        for r in read_csv(d, 'grade_bands', ['species', 'grade', 'from_score', 'to_score']):
            sp = p_enum(r['species'], SPECIES)
            self.grade_bands.setdefault(sp, []).append(
                (p_score(r['from_score']), p_score(r['to_score']), r['grade']))

        self.contracts = {}
        for r in read_csv(d, 'contracts', ['contract', 'buyer', 'segment', 'priority', 'species', 'floor',
                                           'capacity_bags', 'window_open_utc', 'window_close_utc',
                                           'price_minor', 'price_class', 'certified_only']):
            if r['price_class'] not in self.price_classes:
                raise Unsettled('unknown price class')
            self.contracts[r['contract']] = {
                'contract': r['contract'], 'buyer': r['buyer'],
                'segment': p_enum(r['segment'], SEGMENTS), 'priority': p_int(r['priority']),
                'species': p_enum(r['species'], SPECIES), 'floor': p_score(r['floor']),
                'capacity': p_int(r['capacity_bags']), 'open': p_instant(r['window_open_utc']),
                'close': p_instant(r['window_close_utc']), 'price': p_int(r['price_minor']),
                'class': r['price_class'], 'certified_only': p_enum(r['certified_only'], ('Y', 'N')) == 'Y'}

        self.spot = {}
        for r in read_csv(d, 'spot_prices', ['cycle', 'species', 'grade', 'price_minor', 'price_class']):
            if r['price_class'] not in self.price_classes:
                raise Unsettled('unknown price class')
            self.spot[(p_int(r['cycle']), p_enum(r['species'], SPECIES), r['grade'])] = (
                p_int(r['price_minor']), r['price_class'])

        self.lots = {}
        for r in read_csv(d, 'lots', ['lot', 'cooperative', 'species', 'session_utc', 'ready_utc', 'bags',
                                      'bag_type', 'gross_g', 'moisture_pm', 'haul_rt_cents']):
            n = p_pos(r['lot'])
            if n in self.lots:
                raise Unsettled('duplicate lot')
            if r['cooperative'] not in self.coops:
                raise Unsettled('unknown cooperative')
            if r['bag_type'] not in self.bag_types:
                raise Unsettled('unknown bag type')
            lo = {'lot': n, 'coop': r['cooperative'], 'species': p_enum(r['species'], SPECIES),
                  'session': p_instant(r['session_utc']), 'ready': p_instant(r['ready_utc']),
                  'bags': p_int(r['bags']), 'bag_type': r['bag_type'], 'gross': p_int(r['gross_g']),
                  'moisture': p_int(r['moisture_pm']), 'haul': p_int(r['haul_rt_cents'])}
            lo['scycle'] = self.cycle_of(lo['session'])
            lo['rcycle'] = self.cycle_of(lo['ready'])
            if lo['scycle'] is None or lo['rcycle'] is None:
                raise Unsettled('instant in no cycle')
            lo['net'] = lo['gross'] - lo['bags'] * self.bag_types[lo['bag_type']]
            self.lots[n] = lo

        self.sheets = []
        seen = set()
        for r in read_csv(d, 'sheets', ['sheet', 'lot', 'code', 'taint_cups', 'fault_cups', 'flag',
                                        'replaces'] + ATTRS):
            s = p_pos(r['sheet'])
            if s in seen:
                raise Unsettled('duplicate sheet')
            seen.add(s)
            blanks = [a for a in ATTRS if r[a] == '']
            withdrawal = len(blanks) == len(ATTRS)
            sh = {'sheet': s, 'lot': p_int(r['lot']), 'code': r['code'],
                  'flag': p_enum(r['flag'], ('Y', 'N')),
                  'replaces': p_int(r['replaces']) if r['replaces'] != '' else None,
                  'withdrawal': withdrawal}
            if withdrawal:
                for fld in ('taint_cups', 'fault_cups'):
                    if r[fld] != '':
                        p_int(r[fld])
            else:
                for a in ATTRS:
                    if r[a] == '':
                        raise Unsettled('partially blank sheet')
                sh['attrs'] = {a: p_int(r[a]) for a in ATTRS}
                sh['taint'] = p_int(r['taint_cups'])
                sh['fault'] = p_int(r['fault_cups'])
            self.sheets.append(sh)

        self.certs = []
        for r in read_csv(d, 'board_certificates', ['lot', 'certified_score']):
            self.certs.append((p_int(r['lot']), p_score(r['certified_score'])))

    # -------------------------------------------------------- time helpers
    def union_date(self, inst):
        off = self.sum_off if self.sum_from <= inst < self.sum_to else self.std_off
        return (inst + timedelta(minutes=off)).date()

    def cycle_of(self, inst):
        d = self.union_date(inst)
        for c, s, e in self.cycles:
            if s <= d < e:
                return c
        return None

    def code_cupper(self, code, inst):
        for a, b, cp in self.codes.get(code, []):
            if a <= inst and (b is None or inst < b):
                return cp
        return None

    def lab_of(self, cupper, inst):
        for a, b, lab in self.lab_assign.get(cupper, []):
            if a <= inst and (b is None or inst < b):
                return lab
        return None

    def licensed(self, cupper, inst):
        return any(a <= inst < b for a, b in self.licences.get(cupper, []))

    def price_cents_per_gram(self, minor, cls):
        return Fraction(minor, 10 ** (self.price_classes[cls] + 1))


# ---------------------------------------------------------------- sheets

def qualifying_sheets(ex):
    superseded = set()
    byno = {sh['sheet'] for sh in ex.sheets}
    for sh in ex.sheets:
        if sh['replaces'] is not None and sh['replaces'] in byno:
            superseded.add(sh['replaces'])
    groups = {}
    for sh in ex.sheets:
        if sh['sheet'] in superseded or sh['withdrawal']:
            continue
        lot = ex.lots.get(sh['lot'])
        if lot is None:
            continue
        cp = ex.code_cupper(sh['code'], lot['session'])
        if cp is None:
            continue
        groups.setdefault((sh['lot'], cp), []).append(sh)
    qual = {}
    for (ln, cp), rows in groups.items():
        sh = max(rows, key=lambda r: r['sheet'])
        lot = ex.lots[ln]
        if sh['flag'] != 'N':
            continue
        if not ex.licensed(cp, lot['session']):
            continue
        form = ex.forms[ex.cuppers[cp]]
        if form['species'] != lot['species']:
            continue
        lab = ex.lab_of(cp, lot['session'])
        if lab is None:
            continue
        raw = form['base']
        for a in ATTRS:
            raw += sh['attrs'][a] * form['w_' + a]
        raw -= sh['taint'] * form['taint'] + sh['fault'] * form['fault']
        qual.setdefault(ln, []).append({'sheet': sh['sheet'], 'cupper': cp, 'lab': lab, 'raw': raw})
    for v in qual.values():
        v.sort(key=lambda s: s['sheet'])
    return qual


# ---------------------------------------------------------------- integer system solver

def merge_constraints(cons):
    merged = {}
    for coef, lo, hi in cons:
        key = tuple(sorted(coef.items()))
        if key in merged:
            a, b = merged[key]
            merged[key] = (max(a, lo), min(b, hi))
        else:
            merged[key] = (lo, hi)
    out = []
    for key, (lo, hi) in merged.items():
        if lo > hi:
            return None
        out.append((dict(key), lo, hi))
    return out


def rref(rows, nv):
    """rows: list of lists of Fractions, length nv+1 (last = rhs). Returns (reduced, pivots)."""
    rows = [list(r) for r in rows]
    piv = []
    r = 0
    for col in range(nv):
        sel = None
        for i in range(r, len(rows)):
            if rows[i][col] != 0:
                sel = i
                break
        if sel is None:
            continue
        rows[r], rows[sel] = rows[sel], rows[r]
        pv = rows[r][col]
        rows[r] = [x / pv for x in rows[r]]
        for i in range(len(rows)):
            if i != r and rows[i][col] != 0:
                f = rows[i][col]
                rows[i] = [a - f * b for a, b in zip(rows[i], rows[r])]
        piv.append(col)
        r += 1
    for i in range(r, len(rows)):
        if rows[i][nv] != 0:
            return None, None
    return rows[:r], piv


def solve_integer_system(nv, box, cons, cap):
    """Enumerate every integer point in the box satisfying all constraints.

    box: list of (lo, hi) per variable (None means unbounded/irrelevant).
    cons: list of (coef dict, lo, hi).
    Returns (solutions, free_vars) where free_vars are variables absent from every
    constraint; solutions give those variables the value None.  None is returned when
    the number of solutions exceeds cap.
    """
    cons = merge_constraints(cons)
    if cons is None:
        return [], set()
    used = set()
    for coef, lo, hi in cons:
        used.update(coef)
    free_vars = set(range(nv)) - used
    eqs = []
    ineqs = []
    for coef, lo, hi in cons:
        if lo == hi:
            eqs.append((coef, lo))
        else:
            ineqs.append((coef, lo, hi))
    rows = []
    for coef, v in eqs:
        row = [Fraction(0)] * (nv + 1)
        for i, c in coef.items():
            row[i] = Fraction(c)
        row[nv] = Fraction(v)
        rows.append(row)
    red, piv = rref(rows, nv)
    if red is None:
        return [], free_vars
    pivset = set(piv)
    # pivot var i = const + sum over free of coef * var
    expr = {}
    for row, p in zip(red, piv):
        expr[p] = (row[nv], {j: -row[j] for j in range(nv) if j not in pivset and row[j] != 0})
    search = [i for i in sorted(used) if i not in pivset]
    # reduced constraints over search vars (Fraction coefficients)
    def substitute(coef):
        const = Fraction(0)
        acc = {}
        for i, c in coef.items():
            c = Fraction(c)
            if i in pivset:
                base, terms = expr[i]
                const += c * base
                for j, cj in terms.items():
                    acc[j] = acc.get(j, Fraction(0)) + c * cj
            else:
                acc[i] = acc.get(i, Fraction(0)) + c
        return const, {k: v for k, v in acc.items() if v != 0}

    rcons = []
    for coef, lo, hi in ineqs:
        const, acc = substitute(coef)
        rcons.append((acc, Fraction(lo) - const, Fraction(hi) - const))
    for i in sorted(used):
        if box[i] is None:
            continue
        lo, hi = box[i]
        const, acc = substitute({i: 1})
        rcons.append((acc, Fraction(lo) - const, Fraction(hi) - const))
    # scale to integers
    icons = []
    for acc, lo, hi in rcons:
        dens = [v.denominator for v in acc.values()] + [lo.denominator, hi.denominator]
        m = 1
        for dd in dens:
            m = m * dd // gcd(m, dd)
        co = {k: int(v * m) for k, v in acc.items()}
        ilo = Fraction(lo * m)
        ihi = Fraction(hi * m)
        if not co:
            if not (ilo <= 0 <= ihi):
                return [], free_vars
            continue
        icons.append((co, -((-ilo.numerator) // ilo.denominator), ihi.numerator // ihi.denominator))

    by_var = {}
    for k, (co, lo, hi) in enumerate(icons):
        for i in co:
            by_var.setdefault(i, []).append(k)

    dom = {}
    for i in search:
        b = box[i]
        dom[i] = (b[0], b[1]) if b is not None else (-1000, 1000)

    def propagate(dom, queue):
        dom = dict(dom)
        q = list(queue)
        while q:
            k = q.pop()
            co, lo, hi = icons[k]
            smin = smax = 0
            for i, c in co.items():
                a, b = dom[i]
                if c > 0:
                    smin += c * a
                    smax += c * b
                else:
                    smin += c * b
                    smax += c * a
            if smin > hi or smax < lo:
                return None
            for i, c in co.items():
                a, b = dom[i]
                if c > 0:
                    na = -((-(lo - (smax - c * b))) // c)
                    nb = (hi - (smin - c * a)) // c
                else:
                    na = -((-(hi - (smin - c * b))) // c)
                    nb = (lo - (smax - c * a)) // c
                na = max(a, na)
                nb = min(b, nb)
                if na > nb:
                    return None
                if (na, nb) != (a, b):
                    dom[i] = (na, nb)
                    smin += (c * (na - a)) if c > 0 else (c * (nb - b))
                    smax += (c * (nb - b)) if c > 0 else (c * (na - a))
                    for k2 in by_var.get(i, ()):
                        if k2 not in q:
                            q.append(k2)
        return dom

    sols = []
    overflow = [False]

    def finish(dom):
        vals = [None] * nv
        for i in search:
            vals[i] = dom[i][0]
        for p in piv:
            base, terms = expr[p]
            v = base + sum(c * vals[j] for j, c in terms.items())
            if v.denominator != 1:
                return
            vals[p] = int(v)
        for i in range(nv):
            if vals[i] is None or i in free_vars:
                continue
            if box[i] is not None and not (box[i][0] <= vals[i] <= box[i][1]):
                return
        for coef, lo, hi in cons:
            s = 0
            for i, c in coef.items():
                s += c * vals[i]
            if not (lo <= s <= hi):
                return
        for i in free_vars:
            vals[i] = None
        sols.append(tuple(vals))

    def rec(dom):
        if overflow[0]:
            return
        best = None
        for i in search:
            a, b = dom[i]
            if b > a and (best is None or b - a < dom[best][1] - dom[best][0]):
                best = i
        if best is None:
            finish(dom)
            if len(sols) > cap:
                overflow[0] = True
            return
        a, b = dom[best]
        for v in range(a, b + 1):
            d2 = dict(dom)
            d2[best] = (v, v)
            d3 = propagate(d2, by_var.get(best, ()))
            if d3 is not None:
                rec(d3)
            if overflow[0]:
                return

    d0 = propagate(dom, range(len(icons)))
    if d0 is not None:
        rec(d0)
    if overflow[0]:
        return None, free_vars
    return sols, free_vars


def gcd(a, b):
    while b:
        a, b = b, a % b
    return a


# ---------------------------------------------------------------- calibration

def calibrate(ex, qual, scored):
    """Return (personal, laboratory) dicts keyed by (subject, cycle)."""
    families = []
    for cp in sorted(ex.cuppers):
        if cp not in ex.heads:
            families.append(('p', cp))
    all_labs = set(ex.labs)
    for rows in ex.lab_assign.values():
        for a, b, lab in rows:
            all_labs.add(lab)
    for lab in sorted(all_labs):
        families.append(('l', lab))
    fidx = {f: i for i, f in enumerate(families)}
    nf = len(families)
    ncyc = len(ex.cycle_order)

    # one constraint per certified lot, in the lot's session cycle
    cyc_cons = {c: [] for c in ex.cycle_order}
    for ln, cert in ex.certs:
        if ln not in ex.lots:
            continue
        if ln not in scored:
            raise Unsettled('certificate for unscored lot')
        sheets = qual[ln]
        n = len(sheets)
        coef = {}
        for s in sheets:
            if s['cupper'] not in ex.heads:
                k = fidx[('p', s['cupper'])]
                coef[k] = coef.get(k, 0) + 1
            k = fidx[('l', s['lab'])]
            coef[k] = coef.get(k, 0) + 1
        base = n * cert - sum(s['raw'] for s in sheets)
        lo = -((-(2 * base - n)) // 2)
        hi = -((-(2 * base + n)) // 2) - 1
        cyc_cons[ex.lots[ln]['scycle']].append((coef, lo, hi))
    for c in ex.cycle_order:
        merged = merge_constraints(cyc_cons[c])
        if merged is None:
            raise Unsettled('conflicting certificates in one cycle')
        cyc_cons[c] = merged

    fambox = [(-24, 24) if f[0] == 'p' else (-30, 30) for f in families]

    def build(blocks):
        """blocks[f][cycle_pos] = variable index; returns (nv, box, cons)."""
        nv = max(max(b) for b in blocks) + 1
        box = [None] * nv
        for f in range(nf):
            for v in blocks[f]:
                box[v] = fambox[f]
        cons = []
        for ci, c in enumerate(ex.cycle_order):
            for coef, lo, hi in cyc_cons[c]:
                nc = {}
                for f, k in coef.items():
                    v = blocks[f][ci]
                    nc[v] = nc.get(v, 0) + k
                cons.append((nc, lo, hi))
        return nv, box, cons

    def blocks_for(pattern):
        """pattern: set of (family, transition index) where transition t separates
        cycle positions t-1 and t."""
        blocks = []
        nxt = 0
        for f in range(nf):
            row = []
            cur = nxt
            nxt += 1
            for ci in range(ncyc):
                if ci > 0 and (f, ci) in pattern:
                    cur = nxt
                    nxt += 1
                row.append(cur)
            blocks.append(row)
        return blocks

    def solve_pattern(pattern):
        blocks = blocks_for(pattern)
        nv, box, cons = build(blocks)
        sols, free = solve_integer_system(nv, box, cons, SOLUTION_CAP)
        return blocks, sols, free

    # a revision slot (f, ci) lets family f take a new value from cycle position ci on;
    # only families that some certificate constrains can ever need one
    constrained = set()
    for c in ex.cycle_order:
        for coef, lo, hi in cyc_cons[c]:
            constrained.update(coef)
    slots = [(f, ci) for f in sorted(constrained) for ci in range(1, ncyc)]

    for k in range(0, MAX_REVISIONS + 1):
        found = []
        for comb in combinations(slots, k):
            blocks, sols, free = solve_pattern(frozenset(comb))
            if sols is None:
                raise Unsettled('calibration search overflow')
            if sols:
                found.append((blocks, sols, free))
        if found:
            return assemble(ex, families, found, nf, ncyc)
    raise Unsettled('no admissible calibration')


def assemble(ex, families, found, nf, ncyc):
    """Collect the value of every (family, cycle) over all minimal assignments."""
    vals = [[set() for _ in range(ncyc)] for _ in range(nf)]
    for blocks, sols, free in found:
        for sol in sols:
            for f in range(nf):
                for ci in range(ncyc):
                    v = sol[blocks[f][ci]]
                    vals[f][ci].add(v)
    personal = {}
    laboratory = {}
    for f, fam in enumerate(families):
        for ci, c in enumerate(ex.cycle_order):
            s = vals[f][ci]
            v = next(iter(s)) if len(s) == 1 else None
            if fam[0] == 'p':
                personal[(fam[1], c)] = v
            else:
                laboratory[(fam[1], c)] = v
    for cp in ex.heads:
        for c in ex.cycle_order:
            personal[(cp, c)] = 0
    return personal, laboratory


# ---------------------------------------------------------------- settlement

def settle(ex):
    qual = qualifying_sheets(ex)
    scored = {ln for ln in ex.lots if len(qual.get(ln, [])) >= ex.min_sheets}
    personal, laboratory = calibrate(ex, qual, scored)

    lots = ex.lots
    info = {}
    for ln in sorted(lots):
        lot = lots[ln]
        sheets = qual.get(ln, [])
        rec = {'lot': ln, 'nqual': len(sheets), 'scored': ln in scored}
        if ln in scored:
            total = 0
            for s in sheets:
                pc = personal[(s['cupper'], lot['scycle'])]
                lc = laboratory[(s['lab'], lot['scycle'])]
                if pc is None or lc is None:
                    raise Unsettled('ambiguous correction')
                total += s['raw'] + pc + lc
            mean = Fraction(total, len(sheets))
            rec['mean'] = mean
            rec['cup'] = rhu(mean)
            grade = None
            for frm, to, g in ex.grade_bands.get(lot['species'], []):
                if frm <= rec['cup'] < to:
                    grade = (g, frm)
                    break
            if grade is None:
                raise Unsettled('no grade band')
            rec['grade'], rec['band_from'] = grade
            if (lot['rcycle'], lot['species'], rec['grade']) not in ex.spot:
                raise Unsettled('no spot price')
        info[ln] = rec

    def lot_value(ln, minor, cls, public):
        lot = lots[ln]
        coop = ex.coops[lot['coop']]
        cert = bool(coop['mode'] & 1)
        net = lot['net']
        if public:
            e = ex.price_classes[cls]
            cpk = rhu(Fraction(minor * 100, 10 ** e))
            amount = rhu(Fraction(cpk * net, 1000))
            if cert:
                pe = ex.price_classes[ex.prem_class]
                pcpk = rhu(Fraction(ex.prem_minor * 100, 10 ** pe))
                amount += rhu(Fraction(pcpk * net, 1000))
        else:
            total = net * ex.price_cents_per_gram(minor, cls)
            if cert:
                total += net * ex.price_cents_per_gram(ex.prem_minor, ex.prem_class)
            amount = rhu(total)
        moisture = 0
        if lot['moisture'] > ex.moisture_max:
            moisture = (lot['moisture'] - ex.moisture_max) * lot['bags'] * ex.moisture_pen
        haul = (2 * lot['haul']) // 3
        return amount - moisture - haul

    def spot_value(ln):
        lot = lots[ln]
        minor, cls = ex.spot[(lot['rcycle'], lot['species'], info[ln]['grade'])]
        return lot_value(ln, minor, cls, False)

    coop_lots = {}
    for ln in sorted(scored):
        coop_lots.setdefault(lots[ln]['coop'], []).append(ln)

    def settlement_order(lns):
        return sorted(lns, key=lambda n: (lots[n]['ready'], n))

    withheld = {}
    closing = {}
    pledged = set()
    allowance = {}

    def recover(name, lns, value_of, mark_pledged):
        coop = ex.coops[name]
        bps = ex.pre_bps if (coop['mode'] & 2) else ex.std_bps
        bal = coop['opening']
        allow = {c: ex.cycle_cap for c in ex.cycle_order}
        for ln in settlement_order(lns):
            val = value_of(ln)
            due = (val * bps) // 10000 if val > 0 else 0
            rc = lots[ln]['rcycle']
            take = min(due, bal, allow[rc])
            bal -= take
            allow[rc] -= take
            withheld[ln] = take
            if mark_pledged and bal > 0:
                pledged.add(ln)
        closing[name] = bal
        allowance[name] = allow

    # 12.4: cooperatives holding both agreements recover before allocation
    for name in sorted(ex.coops):
        if ex.coops[name]['mode'] == 3 and coop_lots.get(name):
            recover(name, coop_lots[name], spot_value, True)

    # section 7: contract allocation
    order = sorted((ln for ln in scored if ln not in pledged),
                   key=lambda n: (info[n]['cup'], lots[n]['ready'], n), reverse=True)
    clist = sorted(ex.contracts.values(), key=lambda c: (c['priority'], c['contract']))
    remaining = {c['contract']: c['capacity'] for c in clist}
    role = {}
    for ln in order:
        lot = lots[ln]
        coop = ex.coops[lot['coop']]
        cert = bool(coop['mode'] & 1)
        chosen = None
        for c in clist:
            if c['species'] != lot['species']:
                continue
            if Fraction(c['floor']) > info[ln]['mean']:
                continue
            if not (c['open'] <= lot['ready'] < c['close']):
                continue
            if remaining[c['contract']] < lot['bags']:
                continue
            if c['certified_only'] and not cert:
                continue
            chosen = c
            break
        if chosen is not None:
            remaining[chosen['contract']] -= lot['bags']
            role[ln] = chosen['contract']
        else:
            role[ln] = 'spot'
    for ln in pledged:
        role[ln] = 'pledged'

    # values
    value = {}
    for ln in sorted(scored):
        r = role[ln]
        if r in ('spot', 'pledged'):
            value[ln] = spot_value(ln)
        else:
            c = ex.contracts[r]
            value[ln] = lot_value(ln, c['price'], c['class'], c['segment'] == 'public')

    # recovery for the remaining cooperatives
    for name in sorted(ex.coops):
        if ex.coops[name]['mode'] != 3 and coop_lots.get(name):
            recover(name, coop_lots[name], lambda ln: value[ln], False)

    for ln in sorted(scored):
        info[ln]['role'] = role[ln]
        info[ln]['value'] = value[ln]
        info[ln]['withheld'] = withheld[ln]
        info[ln]['net'] = value[ln] - withheld[ln]
    return {'qual': qual, 'scored': scored, 'info': info, 'role': role, 'closing': closing,
            'personal': personal, 'laboratory': laboratory}


# ---------------------------------------------------------------- reports

def build_reports(ex, res):
    info = res['info']
    scored = res['scored']
    lots = ex.lots
    reports = {}

    unscored = [{'lot': ln, 'qualifying_sheets': info[ln]['nqual']}
                for ln in sorted(lots) if ln not in scored]
    on_band = [ln for ln in sorted(scored) if info[ln]['cup'] == info[ln]['band_from']]
    spot_open = []
    for ln in sorted(scored):
        if info[ln]['role'] != 'spot':
            continue
        lot = lots[ln]
        for c in ex.contracts.values():
            if c['species'] != lot['species']:
                continue
            if Fraction(c['floor']) > info[ln]['mean']:
                continue
            if c['open'] <= lot['ready'] < c['close']:
                spot_open.append(ln)
                break
    reports['data_quality.json'] = {'unscored': unscored, 'on_band_bound': on_band,
                                   'spot_with_open_floor': spot_open}

    audit = []
    for ln in sorted(lots):
        r = info[ln]
        if ln in scored:
            audit.append({'lot': ln, 'cup_score': fmt_score(r['cup']), 'grade': r['grade'],
                          'role': r['role'], 'value_cents': r['value']})
        else:
            audit.append({'lot': ln, 'cup_score': None, 'grade': None, 'role': 'unscored',
                          'value_cents': None})
    reports['policy_audit.json'] = {'lots': audit}

    for region in LAYOUT_REGIONS:
        coops = []
        for name in sorted(n for n, c in ex.coops.items() if c['region'] == region):
            lns = [ln for ln in sorted(scored) if lots[ln]['coop'] == name]
            if not lns:
                continue
            coops.append({
                'cooperative': name,
                'scored_lots': len(lns),
                'contract_lots': sum(1 for ln in lns if info[ln]['role'] not in ('spot', 'pledged')),
                'spot_lots': sum(1 for ln in lns if info[ln]['role'] == 'spot'),
                'pledged_lots': sum(1 for ln in lns if info[ln]['role'] == 'pledged'),
                'value_cents': sum(info[ln]['value'] for ln in lns),
                'withheld_cents': sum(info[ln]['withheld'] for ln in lns),
                'net_cents': sum(info[ln]['net'] for ln in lns),
                'closing_balance_cents': res['closing'][name]})
        bags = {}
        for ln in sorted(scored):
            if ex.coops[lots[ln]['coop']]['region'] != region:
                continue
            if info[ln]['role'] in ('spot', 'pledged'):
                continue
            rc = lots[ln]['rcycle']
            bags[rc] = bags.get(rc, 0) + lots[ln]['bags']
        busiest = None
        if bags:
            best = max(bags.values())
            busiest = min(c for c in ex.cycle_order if bags.get(c, -1) == best)
        total_value = sum(c['value_cents'] for c in coops)
        reports['region_%s.json' % region] = {
            'region': region, 'cooperatives': coops, 'value_cents': total_value,
            'withheld_cents': sum(c['withheld_cents'] for c in coops),
            'net_cents': sum(c['net_cents'] for c in coops),
            'busiest_cycle': busiest,
            'value_alert': total_value >= ex.regions[region]}

    for seg in SEGMENTS:
        items = []
        for cid in sorted(c for c, v in ex.contracts.items() if v['segment'] == seg):
            lns = [ln for ln in sorted(scored) if info[ln]['role'] == cid]
            items.append({'contract': cid, 'lots': lns,
                          'bags': sum(lots[ln]['bags'] for ln in lns),
                          'value_cents': sum(info[ln]['value'] for ln in lns),
                          'withheld_cents': sum(info[ln]['withheld'] for ln in lns)})
        reports['segment_%s.json' % seg] = {
            'segment': seg, 'contracts': items,
            'bags': sum(i['bags'] for i in items),
            'value_cents': sum(i['value_cents'] for i in items),
            'withheld_cents': sum(i['withheld_cents'] for i in items)}

    grades = {}
    for sp in sorted(ex.grade_bands):
        grades[sp] = {g: 0 for _, _, g in ex.grade_bands[sp]}
    for ln in scored:
        grades[lots[ln]['species']][info[ln]['grade']] += 1
    contract_lots = [ln for ln in scored if info[ln]['role'] not in ('spot', 'pledged')]
    reports['summary.json'] = {
        'scored_lots': len(scored),
        'unscored_lots': len(lots) - len(scored),
        'grades': grades,
        'contract_lots': len(contract_lots),
        'contract_bags': sum(lots[ln]['bags'] for ln in contract_lots),
        'spot_lots': sum(1 for ln in scored if info[ln]['role'] == 'spot'),
        'pledged_lots': sum(1 for ln in scored if info[ln]['role'] == 'pledged'),
        'value_cents': sum(info[ln]['value'] for ln in scored)}
    return reports


def main(argv):
    if len(argv) != 3:
        sys.stderr.write('usage: derive_report.py DATA_DIR OUT_DIR\n')
        return 2
    data_dir, out_dir = argv[1], argv[2]
    try:
        ex = Extract(data_dir)
        res = settle(ex)
        reports = build_reports(ex, res)
    except Unsettled as exc:
        sys.stderr.write('not settled: %s\n' % (exc,))
        return 1
    if not os.path.isdir(out_dir):
        os.makedirs(out_dir)
    for name in REPORTS:
        with open(os.path.join(out_dir, name), 'w', encoding='utf-8') as fh:
            fh.write(json.dumps(reports[name], indent=2, sort_keys=True) + '\n')
    out = ''.join(out_dir + '/' + name + '\n' for name in REPORTS)
    sys.stdout.write(out)
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv))
