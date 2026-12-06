#!/usr/bin/env python3
"""Cloud Shell: per-arm report of exp-shards.sh (latency, vCPU-minutes, critical path, reds by step). Prints JSON."""
import json, glob, os, subprocess, collections, statistics
env = dict(t.split('=', 1) for l in open(os.path.expanduser('~/wae-train.env')) for t in l.split() if '=' in t)
d = os.path.expanduser('~/exp-results'); os.makedirs(d, exist_ok=True)
for pat in ('exp*', '_logs/exp*', '_dup/exp*'):
    subprocess.run(['az', 'storage', 'blob', 'download-batch', '--account-name', env['SA'], '--auth-mode', 'login', '-s', 'results',
                    '-d', d, '--pattern', pat, '--overwrite', '-o', 'none', '--only-show-errors'], check=False)
J = collections.defaultdict(list)
for f in glob.glob(d + '/exp*/*.json'): r = json.load(open(f)); J[r['job']].append(r)
q = lambda xs, p: round(sorted(xs)[min(len(xs) - 1, int(p * len(xs)))], 1) if xs else None
arms = collections.defaultdict(lambda: dict(lat=[], vcpu=[], crit_share=[], reds=collections.Counter(), cands=0, incomplete=0))
for job, rs in J.items():
    a = arms[job[3]]; n = int(rs[0]['shard'].split('/')[1]); a['cands'] += 1
    if len(rs) < n: a['incomplete'] += 1; continue
    e = min(r['enq'] for r in rs); walls = [r['end'] - r['start'] for r in rs]
    a['lat'].append(max(r['end'] for r in rs) - e); a['vcpu'].append(sum(w * r.get('cpus', 2) for w, r in zip(walls, rs)) / 60)
    a['crit_share'].append(max(walls) / statistics.mean(walls))
    for r in rs:
        if r['rc']: a['reds'][r['fail'].strip() or 'rc!=0 (no step named)'] += 1
out = {k: dict(candidates=v['cands'], incomplete=v['incomplete'], latency_s=dict(p50=q(v['lat'], .5), p95=q(v['lat'], .95), max=round(max(v['lat']), 1) if v['lat'] else None),
               vcpu_min_per_candidate=dict(p50=q(v['vcpu'], .5), mean=round(statistics.mean(v['vcpu']), 1) if v['vcpu'] else None),
               slowest_over_mean_shard=q(v['crit_share'], .5), red_shards_by_step=dict(v['reds']))
       for k, v in sorted(arms.items())}
out['failure_logs_captured'] = len(glob.glob(d + '/_logs/*')); out['duplicates_recorded'] = len(glob.glob(d + '/_dup/*'))
print(json.dumps(out, indent=1))
