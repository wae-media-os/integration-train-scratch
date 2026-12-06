#!/usr/bin/env python3
"""Cloud Shell: per-ADMISSION-COHORT report of a rate-load run (verification-plane throughput only; this is NOT governed
PR merge throughput). Cohort = the load phase a candidate was admitted (enqueued) in, from its job name rate<R>-<k>.
Usage: python3 analyze_cohorts.py <slots> <ramp_minutes> <phase R:minutes>... [--price-per-vm-hour P --vms N --hours H]
Reports per phase: offered (admitted) and completed candidates, completion rate within the phase and after it, backlog
growth (admitted - completed by phase end), queue wait p50/p95/p99 per shard, candidate latency p50/p95/p99, slot
utilization, missing shards, malformed/blank evidence fields, and steady state = cohorts admitted after <ramp_minutes>.
Duplicate deliveries are NOT detectable from blobs (same name overwrites); stated as a limit in the output."""
import json, glob, os, subprocess, sys, collections
env = dict(t.split('=', 1) for l in open(os.path.expanduser('~/wae-train.env')) for t in l.split() if '=' in t)
d = os.path.expanduser('~/wae-results'); os.makedirs(d, exist_ok=True)
subprocess.run(['az', 'storage', 'blob', 'download-batch', '--account-name', env['SA'], '--auth-mode', 'login', '-s', 'results', '-d', d,
                '--pattern', 'rate*', '--overwrite', '-o', 'none', '--only-show-errors'], check=True)
subprocess.run(['az', 'storage', 'blob', 'download-batch', '--account-name', env['SA'], '--auth-mode', 'login', '-s', 'results', '-d', d,
                '--pattern', '_dup/rate*', '--overwrite', '-o', 'none', '--only-show-errors'], check=False)
args = sys.argv[1:]; slots = int(args[0]); ramp = float(args[1]); phases = [(int(a.split(':')[0]), float(a.split(':')[1])) for a in args[2:] if ':' in a and not a.startswith('--')]
kv = {args[i][2:]: args[i + 1] for i in range(len(args)) if args[i].startswith('--')}
import re
admitted_log = {}                                                   # admissions from the load generator's own log (authoritative)
if 'log' in kv:
    for m in re.finditer(r'phase rate=(\d+)/h done candidates=(\d+)', open(kv['log']).read()): admitted_log[int(m.group(1))] = int(m.group(2))
q = lambda xs, p: round(sorted(xs)[min(len(xs) - 1, int(p * len(xs)))], 1) if xs else None
rows = []
for f in glob.glob(d + '/rate*/*.json'):
    try: rows.append(json.load(open(f)))
    except Exception: rows.append({'job': os.path.basename(os.path.dirname(f)), 'malformed': True})
jobs = collections.defaultdict(list)
for r in rows: jobs[r['job']].append(r)
malformed = sum(1 for r in rows if r.get('malformed') or r.get('credenv', '') == '' or r.get('rc') is None)
enq0 = min(r['enq'] for r in rows if 'enq' in r)
out = {'note': 'verification-plane throughput (full-tier candidate validations), not end-to-end governed merge throughput',
       'duplicate_deliveries_recorded': len(glob.glob(d + '/_dup/rate*')),
       'duplicate_note': 'recorded only by workers started after the conditional-create change; earlier pools overwrote silently', 'malformed_or_blank_evidence': malformed, 'phases': []}
t_phase = 0.0
for R, M in phases:
    js = sorted((j for j in jobs if j.startswith(f'rate{R}-')), key=lambda j: int(j.split('-')[1]))
    first = min(min(r['enq'] for r in jobs[j]) for j in js) if js else None
    pend = first + M * 60 if first else None
    span_h = M / 60
    comp, lat, waits, miss, fails, busy, steady_adm, steady_done = [], [], [], 0, 0, 0.0, 0, 0
    for j in js:
        rs = jobs[j]; n = 6
        shards = {r['shard'] for r in rs if 'shard' in r}
        if len(shards) < n: miss += n - len(shards); continue
        e = min(r['enq'] for r in rs); end = max(r['end'] for r in rs)
        lat.append(end - e); waits += [r['start'] - r['enq'] for r in rs]; busy += sum(r['end'] - r['start'] for r in rs)
        fails += any(r['rc'] != 0 for r in rs); comp.append(end)
        if e >= first + ramp * 60: steady_adm += 1; steady_done += 1
    adm_steady = sum(1 for j in js if min(r['enq'] for r in jobs[j]) >= first + ramp * 60)
    in_phase = sum(1 for c in comp if c <= pend)
    adm = admitted_log.get(R, len(js))
    never_started = adm - len(js)
    out['phases'].append(dict(offered_rate_per_h=R, minutes=M, admitted=adm, admitted_source='load log' if R in admitted_log else 'results (lower bound)',
        never_started=never_started, achieved_admission_rate_per_h=round(adm / span_h, 1), completed=len(comp), completed_within_phase=in_phase,
        completed_rate_within_phase_per_h=round(in_phase / span_h, 1), backlog_at_phase_end=adm - in_phase,
        steady_cohort_admitted=adm_steady, steady_cohort_completed=steady_done,
        queue_wait_s=dict(p50=q(waits, .5), p95=q(waits, .95), p99=q(waits, .99)),
        candidate_latency_s=dict(p50=q(lat, .5), p95=q(lat, .95), p99=q(lat, .99)),
        slot_utilization=round(busy / (slots * M * 60), 3), missing_shards=miss, candidates_with_failed_shard=fails))
if 'price-per-vm-hour' in kv:
    out['cost_usd_inferred'] = round(float(kv['price-per-vm-hour']) * int(kv['vms']) * float(kv['hours']), 2)
print(json.dumps(out, indent=1))
