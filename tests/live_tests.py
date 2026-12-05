#!/usr/bin/env python3
"""Live GitHub tests for the integration train: compare-and-swap ref updates, merged-detection, rulesets.

Revision 3 (preset rulesets mode; first live run from GitHub Actions). Revision 2: stale-beforeOid on a valid fast-forward, status bound to the verifier App, no credentials in URLs or git config). The Claude session that wrote this cannot create repositories or call GitHub GraphQL
(both are blocked for the session), so these tests must be run by a person or an App that can.

SAFETY: run ONLY against a scratch repository that holds synthetic files. The script refuses any
repository whose name does not contain 'scratch', creates only files with generated placeholder text,
and never reads another repository.

Usage:
    export GH_TOKEN=...                      # token of the INTEGRATOR identity (contents: write, pull requests: write,
                                             # administration: write only if --rulesets is used)
    export GH_VERIFIER_TOKEN=...             # installation token of the VERIFIER App (commit statuses: write)
    export GH_VERIFIER_APP_ID=...            # numeric App id of the verifier; the required status is bound to it
    export GH_OTHER_TOKEN=...                # optional third identity, used to try to forge the status and to write
    export GH_INTEGRATOR_BYPASS_ACTORS='[{"actor_id": <integrator app id>, "actor_type": "Integration", "bypass_mode": "always"}]'
    python3 live_tests.py OWNER/train-scratch-synthetic [--rulesets] [--members 5]
Writes results to live_results.json. Requires git and Python 3.10+. Standard library only.
"""
import json, os, subprocess, sys, tempfile, time, urllib.request, urllib.error

API = "https://api.github.com"

def call(token, method, path, body=None, graphql=False):
    url = API + ("/graphql" if graphql else path)
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, method="POST" if graphql else method)
    req.add_header("Authorization", f"Bearer {token}"); req.add_header("Accept", "application/vnd.github+json")
    req.add_header("X-GitHub-Api-Version", "2022-11-28")
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            txt = r.read().decode(); return r.status, (json.loads(txt) if txt else None)
    except urllib.error.HTTPError as e:
        txt = e.read().decode()
        try: return e.code, json.loads(txt)
        except Exception: return e.code, {"raw": txt[:300]}

GIT_ENV = None
def git_env(token):
    """Credentials reach git only through this process's environment (GIT_CONFIG_COUNT/KEY/VALUE), which git reads as
    transient configuration. Nothing is written to the remote URL, .git/config, a credential helper or the command line."""
    import base64
    basic = base64.b64encode(f"x-access-token:{token}".encode()).decode()
    env = dict(os.environ, GIT_TERMINAL_PROMPT="0", GIT_CONFIG_GLOBAL="/dev/null", GIT_CONFIG_SYSTEM="/dev/null",
               GIT_CONFIG_COUNT="2", GIT_CONFIG_KEY_0="http.https://github.com/.extraheader", GIT_CONFIG_VALUE_0=f"Authorization: Basic {basic}",
               GIT_CONFIG_KEY_1="credential.helper", GIT_CONFIG_VALUE_1="")
    return env

def git(cwd, *a, check=True):
    p = subprocess.run(["git", "-C", cwd, *a], capture_output=True, text=True, env=GIT_ENV)
    if check and p.returncode: raise RuntimeError(f"git {' '.join(a)}: {p.stderr[:300]}")
    return p.stdout.strip() if check else p

def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    if not args or "scratch" not in args[0].lower(): sys.exit("refusing: repository name must contain 'scratch'")
    repo = args[0]; tok = os.environ["GH_TOKEN"]; vtok = os.environ.get("GH_VERIFIER_TOKEN")
    n = int(sys.argv[sys.argv.index("--members") + 1]) if "--members" in sys.argv else 5
    res = {"repo": repo, "started": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "tests": {}}
    T = res["tests"]
    st, r = call(tok, "GET", f"/repos/{repo}")
    if st != 200: sys.exit(f"cannot read {repo}: {st}")
    repo_id = r["node_id"]; branch = r["default_branch"]
    res["visibility"] = r["visibility"]

    work = tempfile.mkdtemp()
    global GIT_ENV
    GIT_ENV = git_env(tok)
    url = f"https://github.com/{repo}.git"                      # no credential in the URL
    git(work, "clone", "-q", url, "r"); w = os.path.join(work, "r")
    cfg = open(os.path.join(w, ".git", "config")).read()
    T["no_credentials_persisted"] = {"pass": tok not in cfg and "extraheader" not in cfg.lower() and "x-access-token" not in cfg
                                     and git(w, "remote", "get-url", "origin") == url}
    git(w, "config", "user.name", "train-scratch"); git(w, "config", "user.email", "train-scratch@example.invalid")
    run = time.strftime("%Y%m%d%H%M%S", time.gmtime())
    base = git(w, "rev-parse", f"origin/{branch}")

    # --- synthetic members: n branches, each one new placeholder file, each a DRAFT pull request
    members = []
    for i in range(n):
        b = f"scratch/{run}/member-{i}"
        git(w, "checkout", "-q", "-b", b, base)
        os.makedirs(os.path.join(w, "synthetic", run), exist_ok=True)
        open(os.path.join(w, "synthetic", run, f"member-{i}.txt"), "w").write(f"placeholder {run} {i}\n")
        git(w, "add", "."); git(w, "commit", "-qm", f"synthetic member {i}"); head = git(w, "rev-parse", "HEAD")
        git(w, "push", "-q", "origin", b)
        st, pr = call(tok, "POST", f"/repos/{repo}/pulls", {"title": f"synthetic member {i} ({run})", "head": b, "base": branch, "draft": True})
        members.append({"branch": b, "head": head, "pr": pr.get("number") if st == 201 else None, "node": pr.get("node_id") if st == 201 else None})
    T["draft_prs_created"] = {"ok": all(m["pr"] for m in members), "n": n}

    # --- build the candidate chain locally: one merge commit per member, pushed as ONE ref (no REST write per member)
    tip = base; chain = []
    for m in members:
        mb = git(w, "merge-base", tip, m["head"])
        tree = git(w, "merge-tree", "--write-tree", f"--merge-base={mb}", tip, m["head"]).splitlines()[0]
        tip = git(w, "commit-tree", tree, "-p", tip, "-p", m["head"], "-m", f"train merge (#{m['pr']})"); chain.append(tip)
    cand = f"train/{run}"
    git(w, "push", "-q", "origin", f"{tip}:refs/heads/{cand}")

    def update_refs(token, name, before, after, force=False):
        q = "mutation($i:UpdateRefsInput!){updateRefs(input:$i){clientMutationId}}"
        v = {"i": {"repositoryId": repo_id, "refUpdates": [{"name": name, "beforeOid": before, "afterOid": after, "force": force}]}}
        st, r = call(token, "POST", "", {"query": q, "variables": v}, graphql=True)
        return {"status": st, "errors": (r or {}).get("errors"), "ok": st == 200 and not (r or {}).get("errors")}
    def main_sha():
        st, r = call(tok, "GET", f"/repos/{repo}/git/ref/heads/{branch}"); return r["object"]["sha"] if st == 200 else None

    # 1. A racing writer moves main from `base` to `racer`. We then build the candidate ON TOP OF `racer`, so that it is a
    #    valid fast-forward from current main, and ask GitHub to apply it with the STALE expected value `base`.
    #    A refusal here can only come from expected-old-value enforcement, not from the fast-forward rule.
    git(w, "checkout", "-q", "-B", "racer", base)
    open(os.path.join(w, "synthetic", run, "racer.txt"), "w").write("racing writer\n"); git(w, "add", "."); git(w, "commit", "-qm", "racer")
    racer = git(w, "rev-parse", "HEAD"); git(w, "push", "-q", "origin", f"{racer}:refs/heads/{branch}")
    base2 = racer; tip2 = base2; chain2 = []
    for m in members:
        mb = git(w, "merge-base", tip2, m["head"])
        tree = git(w, "merge-tree", "--write-tree", f"--merge-base={mb}", tip2, m["head"]).splitlines()[0]
        tip2 = git(w, "commit-tree", tree, "-p", tip2, "-p", m["head"], "-m", f"train merge (#{m['pr']})"); chain2.append(tip2)
    git(w, "push", "-q", "-f", "origin", f"{tip2}:refs/heads/{cand}")
    is_ff = git(w, "merge-base", "--is-ancestor", racer, tip2, check=False).returncode == 0
    r1 = update_refs(tok, f"refs/heads/{branch}", base, tip2)          # stale beforeOid, otherwise valid fast-forward
    T["cas_refuses_stale_before_on_valid_fast_forward"] = {"pass": is_ff and (not r1["ok"]) and main_sha() == racer,
                                                            "candidate_is_fast_forward_of_current_main": is_ff, "detail": r1}
    # control: the same candidate through REST PATCH with force=false and NO expected value is accepted by the fast-forward
    # rule alone; run on a throwaway branch so main is untouched. Shows what the REST call does not protect against.
    ctl = f"scratch/{run}/control"; git(w, "push", "-q", "origin", f"{racer}:refs/heads/{ctl}")
    sc, rc = call(tok, "PATCH", f"/repos/{repo}/git/refs/heads/{ctl}", {"sha": tip2, "force": False})
    T["rest_patch_has_no_expected_old_value"] = {"observed_status": sc, "note": "accepted = fast-forward only, no compare-and-swap"}

    # 2. prefix cannot be published by mistake with the tip's expectation; (policy check is ours; GitHub would accept a prefix)
    T["github_accepts_prefix_if_asked"] = {"note": "GitHub has no notion of 'validated tip'; the integrator must refuse prefixes itself"}

    # 3. correct expected value: accepted, atomically, main == tip
    r3 = update_refs(tok, f"refs/heads/{branch}", base2, tip2)
    T["cas_accepts_correct_before"] = {"pass": r3["ok"] and main_sha() == tip2, "detail": r3}

    # 4. replay of the same update: refused (before no longer matches), main still == tip
    r4 = update_refs(tok, f"refs/heads/{branch}", base2, tip2)
    T["cas_replay_refused"] = {"pass": (not r4["ok"]) and main_sha() == tip2, "detail": r4}

    # 5. non-fast-forward with correct before and force=false: refused
    r5 = update_refs(tok, f"refs/heads/{branch}", tip2, base)
    T["non_fast_forward_refused"] = {"pass": (not r5["ok"]) and main_sha() == tip2, "detail": r5}

    # 6. merged detection for DRAFT pull requests after the fast-forward
    time.sleep(20); states = []
    for m in members:
        st, pr = call(tok, "GET", f"/repos/{repo}/pulls/{m['pr']}"); states.append({"pr": m["pr"], "state": pr.get("state"), "merged": pr.get("merged"), "draft": pr.get("draft"), "merge_commit_sha": pr.get("merge_commit_sha")})
    T["draft_prs_marked_merged"] = {"pass": all(s["merged"] for s in states), "states": states}

    # 7. commit -> pull request association for the train merge commits (used by the main merge guard)
    assoc = []
    for c, m in zip(chain2, members):
        st, prs = call(tok, "GET", f"/repos/{repo}/commits/{c}/pulls"); assoc.append({"commit": c[:12], "expected": m["pr"], "got": [p["number"] for p in prs] if st == 200 else st})
    T["merge_commit_pr_association"] = {"pass": all(a["got"] == [a["expected"]] for a in assoc), "assoc": assoc}

    # 8. rulesets. Either created here (--rulesets, needs administration permission) or PRESET by an admin
    #    (--rulesets-preset): ruleset A "train-writers" (update/deletion/non-fast-forward, bypass = integrator App only) and
    #    ruleset B "train-validation" (required status `WAE / train-authorized` bound to the verifier App id, no bypass),
    #    both on refs/heads/protected/**. The preset mode keeps administration out of every test identity.
    if "--rulesets" in sys.argv or "--rulesets-preset" in sys.argv:
        prot = f"protected/{run}"
        verifier_app_id = int(os.environ["GH_VERIFIER_APP_ID"])     # required: the status is bound to this App, not to its name
        if "--rulesets-preset" in sys.argv:
            rs = call(tok, "GET", f"/repos/{repo}/rules/branches/{prot}")
            T["rulesets_preset_apply"] = {"status": rs[0], "rules": [r.get("type") for r in (rs[1] or [])] if rs[0] == 200 else rs[1]}
        else:
            rsA = {"name": f"writers-{run}", "target": "branch", "enforcement": "active", "conditions": {"ref_name": {"include": [f"refs/heads/{prot}"], "exclude": []}},
                   "rules": [{"type": "update"}, {"type": "deletion"}, {"type": "non_fast_forward"}],
                   "bypass_actors": json.loads(os.environ.get("GH_INTEGRATOR_BYPASS_ACTORS", "[]"))}
            rsB = {"name": f"validation-{run}", "target": "branch", "enforcement": "active", "conditions": {"ref_name": {"include": [f"refs/heads/{prot}"], "exclude": []}},
                   "rules": [{"type": "required_status_checks", "parameters": {"strict_required_status_checks_policy": False, "do_not_enforce_on_create": True,
                              "required_status_checks": [{"context": "WAE / train-authorized", "integration_id": verifier_app_id}]}}], "bypass_actors": []}
            sa, ra = call(tok, "POST", f"/repos/{repo}/rulesets", rsA); sb, rb = call(tok, "POST", f"/repos/{repo}/rulesets", rsB)
            T["rulesets_created"] = {"pass": sa == 201 and sb == 201, "A": sa, "B": sb, "errA": None if sa == 201 else ra, "errB": None if sb == 201 else rb}
        git(w, "push", "-q", "origin", f"{tip2}:refs/heads/{prot}")
        st0, r0 = call(tok, "GET", f"/repos/{repo}/git/ref/heads/{prot}")
        T["protected_branch_created_by_integrator"] = {"pass": st0 == 200 and r0["object"]["sha"] == tip2}
        def prot_sha():
            st, r = call(tok, "GET", f"/repos/{repo}/git/ref/heads/{prot}"); return r["object"]["sha"] if st == 200 else None
        git(w, "checkout", "-q", "-B", "next", tip2); open(os.path.join(w, "synthetic", run, "next.txt"), "w").write("next\n")
        git(w, "add", "."); git(w, "commit", "-qm", "next"); nxt = git(w, "rev-parse", "HEAD"); git(w, "push", "-q", "origin", f"{nxt}:refs/heads/{cand}-next")
        # (a) no status at all: refused, even for the bypass actor of the writers ruleset (bypass of A is not bypass of B)
        r8 = update_refs(tok, f"refs/heads/{prot}", tip2, nxt)
        T["update_without_status_refused"] = {"pass": (not r8["ok"]) and prot_sha() == tip2, "detail": r8}
        # (b) a success status with the right context from an UNAUTHORIZED identity (the integrator itself, and any other token given)
        forged = []
        for label, t in (("integrator", tok), ("other", os.environ.get("GH_OTHER_TOKEN"))):
            if not t: continue
            sf, _ = call(t, "POST", f"/repos/{repo}/statuses/{nxt}", {"state": "success", "context": "WAE / train-authorized", "description": f"forged by {label}"})
            time.sleep(5); rf = update_refs(tok, f"refs/heads/{prot}", tip2, nxt)
            forged.append({"by": label, "status_post": sf, "update_refused": not rf["ok"], "detail": rf})
        T["forged_status_from_unauthorized_identity_refused"] = {"pass": any(f["status_post"] == 201 for f in forged) and all(f["update_refused"] for f in forged)
                                                                 and prot_sha() == tip2, "attempts": forged}
        # (c) the verifier App holds no contents permission: it cannot move the ref itself
        if vtok:
            rv = update_refs(vtok, f"refs/heads/{prot}", tip2, nxt)
            T["verifier_cannot_update_ref"] = {"pass": (not rv["ok"]) and prot_sha() == tip2, "detail": rv}
        # (d) the same status from the verifier App: accepted, with the correct expected old value
        if vtok:
            sv, _ = call(vtok, "POST", f"/repos/{repo}/statuses/{nxt}", {"state": "success", "context": "WAE / train-authorized", "description": "synthetic verifier"})
            time.sleep(5); r9 = update_refs(tok, f"refs/heads/{prot}", tip2, nxt)
            T["update_with_verifier_status_accepted"] = {"pass": sv == 201 and r9["ok"] and prot_sha() == nxt, "status_post": sv, "detail": r9}
        # (e) an identity outside the writers ruleset cannot update even with the verifier status present
        if os.environ.get("GH_OTHER_TOKEN") and vtok:
            git(w, "checkout", "-q", "-B", "next2", nxt); open(os.path.join(w, "synthetic", run, "next2.txt"), "w").write("next2\n")
            git(w, "add", "."); git(w, "commit", "-qm", "next2"); n2 = git(w, "rev-parse", "HEAD"); git(w, "push", "-q", "origin", f"{n2}:refs/heads/{cand}-next2")
            call(vtok, "POST", f"/repos/{repo}/statuses/{n2}", {"state": "success", "context": "WAE / train-authorized", "description": "synthetic verifier"})
            time.sleep(5); r10 = update_refs(os.environ["GH_OTHER_TOKEN"], f"refs/heads/{prot}", nxt, n2)
            T["non_writer_refused_even_with_status"] = {"pass": (not r10["ok"]) and prot_sha() == nxt, "detail": r10}
            # (f) stale expected value on the protected branch with a fully authorized candidate: refused by compare-and-swap
            r11 = update_refs(tok, f"refs/heads/{prot}", tip2, n2)
            T["stale_before_refused_on_protected_with_status"] = {"pass": (not r11["ok"]) and prot_sha() == nxt, "detail": r11}
            # (g) correct expected value, verifier status present, integrator: accepted
            r12 = update_refs(tok, f"refs/heads/{prot}", nxt, n2)
            T["authorized_update_accepted_second"] = {"pass": r12["ok"] and prot_sha() == n2, "detail": r12}
        res["cleanup_note"] = "branches protected/<run>, train/<run>* and scratch/<run>/* remain (synthetic)"

    res["finished"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    res["passed"] = sum(1 for t in T.values() if t.get("pass") is True); res["failed"] = sum(1 for t in T.values() if t.get("pass") is False)
    json.dump(res, open("live_results.json", "w"), indent=1); print(json.dumps({k: v.get("pass", v.get("ok")) for k, v in T.items()}, indent=1))

if __name__ == "__main__":
    main()
