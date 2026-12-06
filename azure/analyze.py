#!/usr/bin/env python3
"""Cloud Shell: download results and summarize (no secrets: results hold timings, exit codes and counts only)."""
import json, glob, os, statistics, subprocess, sys, collections
env = dict(t.split('=', 1) for l in open(os.path.expanduser('~/wae-train.env')) for t in l.split() if '=' in t)
d = os.path.expanduser('~/wae-results'); os.makedirs(d, exist_ok=True)
subprocess.run(['az', 'storage', 'blob', 'download-batch', '--account-name', env['SA'], '--auth-mode', 'login', '-s', 'results', '-d', d, '--overwrite', '-o', 'none'], check=True)
ready = [json.load(open(f)) for f in glob.glob(d + '/_ready/*.json')]
rows = [json.load(open(f)) for f in glob.glob(d + '/*/*.json') if '/_ready/' not in f]
pre = sys.argv[1] if len(sys.argv) > 1 else ''
rows = [r for r in rows if r['job'].startswith(pre)]
q = lambda xs, p: sorted(xs)[min(len(xs) - 1, int(p * len(xs)))] if xs else None
wall = [r['end'] - r['start'] for r in rows]; wait = [r['start'] - r['enq'] for r in rows]
jobs = collections.defaultdict(list)
for r in rows: jobs[r['job']].append(r)
nsh = lambda j: int(jobs[j][0]['shard'].split('/')[1])
done = {j: rs for j, rs in jobs.items() if len(rs) == nsh(j)}
cand_lat = [max(r['end'] for r in rs) - min(r['enq'] for r in rs) for rs in done.values()]
span = (max(r['end'] for r in rows) - min(r['start'] for r in rows)) if rows else 0
print(json.dumps(dict(prefix=pre, workers_ready=len(ready), boot_to_ready_s_p50=q([x['boot_to_ready_s'] for x in ready], .5), boot_to_ready_s_max=q([x['boot_to_ready_s'] for x in ready], 1.0),
  shard_runs=len(rows), rc_nonzero=sum(1 for r in rows if r['rc'] != 0), credenv_nonzero=sum(1 for r in rows if r.get('credenv') not in ('0', '')),
  shard_wall_p50=q(wall, .5), shard_wall_p95=q(wall, .95), shard_wall_max=q(wall, 1.0), queue_wait_p50=q(wait, .5), queue_wait_p95=q(wait, .95),
  candidates_complete=len(done), candidates_all_pass=sum(1 for rs in done.values() if all(r['rc'] == 0 for r in rs)),
  candidate_latency_p50=q(cand_lat, .5), candidate_latency_p95=q(cand_lat, .95), span_s=round(span), candidates_per_hour=round(len(done) / span * 3600, 1) if span else None,
  steps_per_candidate=sorted({sum(int(r['steps'] or 0) for r in rs) for rs in done.values()}),
  fails=sorted({r['fail'] for r in rows if r['rc'] != 0})[:5]), default=lambda x: round(x, 1)))
