#!/usr/bin/env python3
"""OpenTomo OpenRSI-style rolling-pool orchestrator + private GitHub Issues / ghfs bridge.

Standard library only (Python 3.10+). Enforces a hard private-repo gate before ANY GitHub
or ghfs action so OpenTomo research NEVER touches a public repository or public network.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

sys.dont_write_bytecode = True
TOOLS_DIR = Path(__file__).resolve().parent
REPO_DEFAULT = TOOLS_DIR.parent
sys.path.insert(0, str(TOOLS_DIR))

from oqlib import core, life, site, views  # noqa: E402

GHFS_CMD = ["bunx", "@ghfs/cli@0.2.9"]
DEFAULT_POOL_CFG: dict[str, Any] = {
    "max_concurrency": 4,
    "track_quotas": {"poser": 1, "solve": 2, "review": 1},
    "low_water_mark": 4,
    "review_gate": "dual-for-l3",
    "profiles": {
        "astra": {"label": "Astra", "family": "openai", "model": "gpt-6.3-astra", "effort": "high", "cli": "codex"},
        "opus": {"label": "Opus", "family": "anthropic", "model": "opus", "effort": "high", "cli": "claude"},
    },
}

PRIVATE_LEAK_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("home_path", re.compile(r"(?:/Users|/home)/[A-Za-z0-9._-]+")),
    ("secret_token", life.SECRET),
    ("bench_keys_ref", re.compile(r"bench/keys/")),
    ("cases_private_ref", re.compile(r"cases_private/")),
    ("private_email", re.compile(r"[\w.+-]+@(?:gmail|outlook|hotmail|icloud|qq|163)\.", re.I)),
    ("lody_internal", re.compile(r"lody://|agentConfigId|machineId|mcp__lody", re.I)),
]

LABELS: list[tuple[str, str, str]] = [
    ("type:question", "1d76db", "OpenTomo research question card"),
    ("type:attempt", "0e8a16", "Submitted solution attempt"),
    ("type:review", "5319e7", "Cross-model independent review"),
    ("type:audit", "fbca04", "Literature baseline cross-model audit"),
    ("state:proposed", "d4c5f9", "Proposed question awaiting checker & approval"),
    ("state:open", "0e8a16", "Open frozen question accepting attempts"),
    ("state:partly-answered", "bfd4f2", "Has accepted L1-L2 result"),
    ("state:answered", "0052cc", "Has accepted L3-L4 result"),
    ("state:waiting-user", "d93f0b", "Awaiting human confirmation or ruling"),
    ("track:literature", "006b75", "Literature/theory-grounded research track"),
]


def utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def gh_env() -> dict[str, str]:
    env = os.environ.copy()
    env["GH_PAGER"] = ""
    return env


def run_cmd(args: list[str], *, cwd: Path | None = None, input_text: str | None = None, timeout: int = 120) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        args,
        cwd=str(cwd) if cwd else None,
        input=input_text,
        text=True,
        capture_output=True,
        env=gh_env(),
        timeout=timeout,
    )


def run_gh_retry(args: list[str], *, cwd: Path | None = None, timeout: int = 120, attempts: int = 3) -> subprocess.CompletedProcess[str]:
    import time
    last = None
    for i in range(attempts):
        last = run_cmd(args, cwd=cwd, timeout=timeout)
        if last.returncode == 0:
            return last
        if i + 1 < attempts:
            time.sleep(2 * (i + 1))
    assert last is not None
    return last


# ---------- Hard privacy & private-repo gate ----------

def audit_private_payload(text: str) -> list[str]:
    """Fail-closed scan before any text is written to private GitHub Issues or .ghfs."""
    hits: list[str] = []
    for label, rx in PRIVATE_LEAK_PATTERNS:
        if rx.search(text or ""):
            hits.append(label)
    return hits


def sanitize_text(text: str) -> str:
    s = re.sub(r"(?:/Users|/home)/[A-Za-z0-9._-]+", "~", str(text or ""))
    return s


def detect_github_repo(repo_root: Path) -> str:
    r = run_cmd(["git", "-C", str(repo_root), "remote", "get-url", "origin"])
    if r.returncode != 0:
        raise core.OqError(f"cannot read git remote origin: {r.stderr.strip()}")
    url = r.stdout.strip()
    m = re.search(r"github\.com[:/]([^/]+/[^/.]+?)(?:\.git)?$", url)
    if not m:
        raise core.OqError(f"origin is not a GitHub repo URL: {url}")
    return m.group(1)


def assert_repo_private(repo_slug: str, *, allow_mock: dict[str, Any] | None = None) -> dict[str, Any]:
    """Hard gate: refuse ANY GitHub/ghfs operation if the target repo is not strictly PRIVATE."""
    if allow_mock is not None:
        info = allow_mock
    else:
        r = run_gh_retry(["gh", "api", f"repos/{repo_slug}", "--jq", "{nameWithOwner: .full_name, isPrivate: .private, visibility: .visibility, url: .html_url}"], attempts=5)
        if r.returncode != 0:
            raise core.OqError(f"cannot verify repo privacy for {repo_slug}: {r.stderr.strip()}")
        info = json.loads(r.stdout)
    if info.get("isPrivate") is not True or str(info.get("visibility", "")).upper() != "PRIVATE":
        raise core.OqError(f"BLOCKED: {repo_slug} is NOT private ({info.get('visibility')}); OpenTomo never touches public repos")
    return info


# ---------- ghfs wrapper ----------

def ensure_labels(repo_slug: str) -> int:
    assert_repo_private(repo_slug)
    created = 0
    for name, color, desc in LABELS:
        r = run_gh_retry(["gh", "label", "create", name, "-R", repo_slug, "--color", color, "--description", desc, "--force"])
        if r.returncode == 0:
            created += 1
    return created


def ghfs_sync(repo_root: Path, repo_slug: str, full: bool = False) -> str:
    assert_repo_private(repo_slug)
    cmd = [*GHFS_CMD, "sync", "--repo", repo_slug]
    if full:
        cmd.append("--full")
    r = run_gh_retry(cmd, cwd=repo_root, timeout=180)
    if r.returncode != 0:
        raise core.OqError(f"ghfs sync failed: {r.stderr.strip() or r.stdout.strip()}")
    return r.stdout.strip()


def ghfs_execute(repo_root: Path, repo_slug: str, run: bool = False) -> str:
    assert_repo_private(repo_slug)
    # Audit queued execute files before allowing --run
    for fname in ("execute.yml", "execute.md"):
        p = repo_root / ".ghfs" / fname
        if p.is_file():
            hits = audit_private_payload(p.read_text(encoding="utf-8"))
            if hits:
                raise core.OqError(f"BLOCKED: .ghfs/{fname} failed privacy scan: {hits}")
    cmd = [*GHFS_CMD, "execute"]
    if run:
        cmd.append("--run")
    r = run_gh_retry(cmd, cwd=repo_root, timeout=180)
    if r.returncode != 0:
        raise core.OqError(f"ghfs execute failed: {r.stderr.strip() or r.stdout.strip()}")
    return r.stdout.strip()


def list_issues(repo_slug: str) -> list[dict[str, Any]]:
    assert_repo_private(repo_slug)
    r = run_gh_retry(["gh", "issue", "list", "-R", repo_slug, "--state", "all", "--limit", "200", "--json", "number,title,state,labels,url"])
    if r.returncode != 0:
        raise core.OqError(f"gh issue list failed: {r.stderr.strip()}")
    return json.loads(r.stdout or "[]")


def render_question_issue(card: dict[str, Any]) -> tuple[str, str, list[str]]:
    qid = card["id"]
    state = card.get("state") or card.get("status") or "proposed"
    title = f"[{qid}] {card['title']}"
    acc = card.get("acceptance") or {}
    ms = card.get("milestones") or {}
    metric = card.get("metric") or {}
    lines = [
        f"### Question ID", "", qid, "",
        f"### State & Track", "", f"- **State:** `{state}`", f"- **Domain:** `{card.get('domain')}` | **Profile:** `{card.get('profile')}`",
        f"- **Hardware:** `{card.get('hardware')}` (literature/theory/simulation only; zero quantum hardware)", "",
        f"### Statement", "", sanitize_text(card.get("statement") or ""), "",
        f"### Acceptance Rule", "", sanitize_text(acc.get("rule") or ""), "",
        f"### Metric & Milestones", "",
        f"- **Metric:** {sanitize_text(metric.get('text') or 'TBD')} (`{metric.get('name')}`, `{metric.get('direction')}`)",
        *(f"- **{k}:** {sanitize_text(ms.get(k) or 'TBD')}" for k in ("L1", "L2", "L3", "L4")),
        "",
        f"### Falsifier & Vacuity Check", "",
        f"- **Falsifier:** {sanitize_text(card.get('falsifier') or 'TBD')}",
        f"- **Vacuity check:** {sanitize_text(card.get('vacuity_check') or 'TBD')}",
        "",
        f"### Governance", "",
        "- Dual-tier review gate: L1–L2 accepted on frozen sandboxed checker pass (`replayed`); L3–L4 / Grade A require opposite-family review + human confirmation.",
        "- Hidden keys and private test fixtures remain strictly local and gitignored.",
    ]
    body = "\n".join(lines).strip() + "\n"
    hits = audit_private_payload(body)
    if hits:
        raise core.OqError(f"BLOCKED: question issue for {qid} failed privacy scan: {hits}")
    labels = ["type:question", f"state:{state}" if state in ("proposed", "open", "partly-answered", "answered") else "state:proposed", "track:literature"]
    return title, body, labels


def post_or_find_issue(repo_slug: str, title: str, body: str, labels: list[str]) -> dict[str, Any]:
    assert_repo_private(repo_slug)
    hits = audit_private_payload(title + "\n" + body)
    if hits:
        raise core.OqError(f"BLOCKED: issue failed privacy scan: {hits}")
    prefix = title.split("]", 1)[0] + "]" if title.startswith("[") and "]" in title else title
    existing = list_issues(repo_slug)
    for it in existing:
        if it["title"] == title or (prefix.startswith(f"[{core.ID_PREFIX}-") and it["title"].startswith(prefix)):
            return {"created": False, "number": it["number"], "url": it["url"], "title": it["title"]}
    with tempfile.NamedTemporaryFile("w", suffix=".md", delete=False, encoding="utf-8") as fh:
        fh.write(body)
        tmp = Path(fh.name)
    try:
        cmd = ["gh", "issue", "create", "-R", repo_slug, "--title", title, "--body-file", str(tmp)]
        for lb in labels:
            cmd += ["--label", lb]
        r = run_cmd(cmd)
        if r.returncode != 0:
            raise core.OqError(f"gh issue create failed: {r.stderr.strip() or r.stdout.strip()}")
        url = r.stdout.strip().splitlines()[-1].strip()
        m = re.search(r"/issues/(\d+)$", url)
        num = int(m.group(1)) if m else 0
        return {"created": True, "number": num, "url": url, "title": title}
    finally:
        tmp.unlink(missing_ok=True)


def comment_issue(repo_slug: str, number: int, body: str) -> None:
    assert_repo_private(repo_slug)
    hits = audit_private_payload(body)
    if hits:
        raise core.OqError(f"BLOCKED: issue comment failed privacy scan: {hits}")
    with tempfile.NamedTemporaryFile("w", suffix=".md", delete=False, encoding="utf-8") as fh:
        fh.write(body)
        tmp = Path(fh.name)
    try:
        r = run_cmd(["gh", "issue", "comment", str(number), "-R", repo_slug, "--body-file", str(tmp)])
        if r.returncode != 0:
            raise core.OqError(f"gh issue comment failed: {r.stderr.strip()}")
    finally:
        tmp.unlink(missing_ok=True)


# ---------- 4-slot Rolling Pool (OpenRSI op-pipe pattern) ----------

def pool_file(repo_root: Path) -> Path:
    return repo_root / ".local" / "pool.json"


def load_pool(repo_root: Path) -> dict[str, Any]:
    p = pool_file(repo_root)
    if not p.is_file():
        return {"version": 1, "created_at": utc_now(), "updated_at": utc_now(), "config": json.loads(json.dumps(DEFAULT_POOL_CFG)), "active": [], "queue": [], "completed": [], "dropped": []}
    return json.loads(p.read_text(encoding="utf-8"))


def save_pool(repo_root: Path, pool: dict[str, Any]) -> None:
    pool["updated_at"] = utc_now()
    core.write_json(pool_file(repo_root), pool)


def render_thin_solver_prompt(qid: str, work_dir: Path) -> str:
    """OpenRSI thin-prompt principle: 5-line prompt, zero ledger/seal/issue boilerplate."""
    return (
        f"Solve OpenTomo question {qid} inside your prepared work folder `{work_dir}`.\n"
        f"1. Read `question.json`, `ANSWER_FORMAT.md`, `RULES.md`, and the public inputs under `given/data/`.\n"
        f"2. Build deterministic reproducible code under `data/` and a standalone `verify.py` (with negative controls), save its verbatim output to `verification_output.txt`, and run `python3 check.py --public .` to verify format and replay.\n"
        f"3. Write `answer.json`, `attempt.json`, `ANSWER.md` (with `## Result`, `## Analysis`, `## What is not claimed`, `## Open ends`), and `attempts_log.jsonl`.\n"
        f"4. Stay strictly offline (no network, no hardware, no reading outside this folder, single-thread math env vars, < 4 GiB RAM). Stop cleanly with `exit: DO_NOT_SUBMIT` if no valid advance holds."
    )


def render_strict_referee_prompt(qid: str, aid: str, attempt_dir: Path, author_family: str) -> str:
    """OpenRSI thick-checklist referee principle: opposite family, read-only audit."""
    return (
        f"Perform an independent opposite-family review (author family is `{author_family}` — you MUST be a different family) of `{qid}/{aid}` at `{attempt_dir}`.\n"
        f"1. Independently recompute the decisive numbers/claims without trusting the author's prose.\n"
        f"2. Check mechanism causality, overclaims, vacuity controls, statistical calibration, and negative controls.\n"
        f"3. Write `review.json` (matching OpenTomo CONTRACT.md with at least one `decisive: true` row in `recomputed`) and `REVIEW.md` inside your output directory.\n"
        f"4. Do NOT edit `{attempt_dir}` or any frozen card/checker; stay offline and under 4 GiB RAM."
    )


def scan_candidates(repo_root: Path, pool: dict[str, Any]) -> list[dict[str, Any]]:
    """Scan OpenTomo live state to populate the rolling pool queue (no wave barrier)."""
    os.environ["OQ_ROOT"] = str(repo_root)
    active_keys = {(x["track"], x["target"]) for x in pool["active"]}
    queued_keys = {(x["track"], x["target"]) for x in pool["queue"]}
    done_keys = {(x["track"], x["target"]) for x in pool["completed"]}
    added: list[dict[str, Any]] = []
    for c in core.questions():
        qid = c["id"]
        st = c["state"]
        atts = core.attempts(qid) if (Path(c["_dir"]) / "attempts").is_dir() else []
        # Enqueue open / partly-answered questions that do not yet have an L3+ accepted attempt
        if st in ("open", "partly-answered"):
            key = ("solve", qid)
            if key not in active_keys and key not in queued_keys and key not in done_keys:
                item = {"track": "solve", "target": qid, "priority": c.get("priority") or 3, "title": c["title"], "added_at": utc_now()}
                pool["queue"].append(item)
                added.append(item)
                queued_keys.add(key)
        # Enqueue opposite-family reviews for checked L3-L4 attempts or unreviewed waiting-user attempts
        for a in atts:
            chk_lv = ((a.get("check") or {}).get("verdict") or {}).get("level") or 0
            if a["state"] == "checked" and chk_lv >= 3 and not a["reviews"]:
                tgt = f"{qid}/{a['id']}"
                key = ("review", tgt)
                if key not in active_keys and key not in queued_keys and key not in done_keys:
                    item = {"track": "review", "target": tgt, "priority": 1, "author_family": a["agent"]["family"], "added_at": utc_now()}
                    pool["queue"].append(item)
                    added.append(item)
                    queued_keys.add(key)
    pool["queue"].sort(key=lambda x: (0 if x["track"] == "review" else 1, x.get("priority", 5), x["target"]))
    return added


def pop_from_pool(repo_root: Path, pool: dict[str, Any], count: int | None = None, prepare: bool = False) -> list[dict[str, Any]]:
    cfg = pool["config"]
    slots_free = max(0, int(cfg["max_concurrency"]) - len(pool["active"]))
    want = slots_free if count is None else min(count, slots_free)
    quotas = cfg["track_quotas"]
    popped: list[dict[str, Any]] = []
    used = {t: sum(1 for x in pool["active"] if x["track"] == t) for t in quotas}
    for _ in range(want):
        pick_idx = None
        for idx, cand in enumerate(pool["queue"]):
            tr = cand["track"]
            if used.get(tr, 0) < int(quotas.get(tr, 1)):
                pick_idx = idx
                break
        if pick_idx is None:
            break
        cand = pool["queue"].pop(pick_idx)
        tr = cand["track"]
        used[tr] = used.get(tr, 0) + 1
        # Choose profile (opposite family for review!)
        prof_name = "astra"
        if tr == "review" and cand.get("author_family") == "openai":
            prof_name = "opus"
        prof = cfg["profiles"][prof_name]
        work_dir_str = ""
        prompt = ""
        if prepare and tr == "solve":
            work_dir = repo_root / ".tmp" / "pool" / f"solve-{cand['target']}-{prof_name}"
            if work_dir.exists():
                shutil.rmtree(work_dir)
            os.environ["OQ_ROOT"] = str(repo_root)
            life.cmd_prepare(argparse.Namespace(question=cand["target"], dir=str(work_dir)))
            work_dir_str = str(work_dir)
            prompt = render_thin_solver_prompt(cand["target"], work_dir)
        elif tr == "review":
            qid, aid = cand["target"].split("/")
            os.environ["OQ_ROOT"] = str(repo_root)
            a = life.attempt(qid, aid)
            work_dir = repo_root / ".tmp" / "pool" / f"review-{qid}-{aid}-{prof_name}"
            work_dir.mkdir(parents=True, exist_ok=True)
            work_dir_str = str(work_dir)
            prompt = render_strict_referee_prompt(qid, aid, Path(a["_dir"]), cand.get("author_family", "unknown"))
        popped.append({
            "track": tr,
            "target": cand["target"],
            "profile": prof_name,
            "model": prof["model"],
            "family": prof["family"],
            "cli": prof["cli"],
            "work_dir": work_dir_str,
            "prompt": prompt,
        })
    return popped


# ---------- CLI commands ----------

def cmd_audit_private(args: argparse.Namespace) -> int:
    root = Path(args.root).resolve()
    repo_slug = args.repo or detect_github_repo(root)
    info = assert_repo_private(repo_slug)
    print(f"PRIVATE-OK {info['nameWithOwner']} ({info['visibility']})")
    if args.file:
        text = Path(args.file).read_text(encoding="utf-8")
        hits = audit_private_payload(text)
        if hits:
            raise core.OqError(f"privacy scan failed on {args.file}: {hits}")
        print(f"PAYLOAD-OK {args.file} (0 hits)")
    return 0


def cmd_ghfs(args: argparse.Namespace) -> int:
    root = Path(args.root).resolve()
    repo_slug = args.repo or detect_github_repo(root)
    if args.ghfs_cmd == "init-labels":
        n = ensure_labels(repo_slug)
        print(f"Ensured {n} labels on private {repo_slug}")
    elif args.ghfs_cmd == "sync":
        out = ghfs_sync(root, repo_slug, full=args.full)
        print(out or f"Synced private {repo_slug} -> .ghfs/")
    elif args.ghfs_cmd == "execute":
        out = ghfs_execute(root, repo_slug, run=args.run)
        print(out)
    elif args.ghfs_cmd == "status":
        assert_repo_private(repo_slug)
        r = run_cmd([*GHFS_CMD, "status"], cwd=root)
        print(r.stdout.strip() or r.stderr.strip())
    return 0


def cmd_issue(args: argparse.Namespace) -> int:
    root = Path(args.root).resolve()
    os.environ["OQ_ROOT"] = str(root)
    repo_slug = args.repo or detect_github_repo(root)
    if args.issue_cmd == "post-question":
        card = core.question(args.question)
        title, body, labels = render_question_issue(card)
        res = post_or_find_issue(repo_slug, title, body, labels)
        print(json.dumps(res, indent=2))
        if args.sync:
            ghfs_sync(root, repo_slug, full=True)
    elif args.issue_cmd == "post-audit":
        p = Path(args.report).resolve()
        body = sanitize_text(p.read_text(encoding="utf-8"))
        res = post_or_find_issue(repo_slug, args.title, body, ["type:audit", "track:literature"])
        print(json.dumps(res, indent=2))
        if args.sync:
            ghfs_sync(root, repo_slug, full=True)
    elif args.issue_cmd == "comment":
        body = sanitize_text(Path(args.body_file).read_text(encoding="utf-8"))
        comment_issue(repo_slug, args.number, body)
        print(f"Commented on private {repo_slug}#{args.number}")
        if args.sync:
            ghfs_sync(root, repo_slug, full=True)
    return 0


def cmd_pool(args: argparse.Namespace) -> int:
    root = Path(args.root).resolve()
    if args.pool_cmd == "init":
        pool = load_pool(root)
        pool["config"]["max_concurrency"] = args.max_concurrency
        save_pool(root, pool)
        print(f"Initialized pool at {pool_file(root)} (max_concurrency={args.max_concurrency})")
    elif args.pool_cmd == "scan":
        pool = load_pool(root)
        added = scan_candidates(root, pool)
        save_pool(root, pool)
        print(json.dumps({"added": len(added), "queue_size": len(pool["queue"]), "active": len(pool["active"])}, indent=2))
    elif args.pool_cmd == "pop":
        pool = load_pool(root)
        popped = pop_from_pool(root, pool, count=args.count, prepare=args.prepare)
        save_pool(root, pool)
        print(json.dumps({"popped": popped, "remaining_queue": len(pool["queue"])}, indent=2))
    elif args.pool_cmd == "register":
        pool = load_pool(root)
        pool["active"].append({"track": args.track, "target": args.target, "profile": args.profile, "worker_id": args.worker_id, "work_dir": args.work_dir, "started_at": utc_now()})
        save_pool(root, pool)
        print(f"Registered active {args.track}:{args.target} ({args.worker_id})")
    elif args.pool_cmd == "complete":
        pool = load_pool(root)
        kept, done = [], None
        for x in pool["active"]:
            if x.get("worker_id") == args.worker_id or (x.get("track") == args.track and x.get("target") == args.target):
                done = dict(x, finished_at=utc_now(), outcome=args.outcome)
            else:
                kept.append(x)
        pool["active"] = kept
        if done:
            (pool["completed"] if args.outcome != "dropped" else pool["dropped"]).append(done)
        save_pool(root, pool)
        print(json.dumps({"completed": done, "active": len(pool["active"])}, indent=2))
    elif args.pool_cmd == "status":
        pool = load_pool(root)
        print(json.dumps({"config": pool["config"], "active": pool["active"], "queue": pool["queue"], "completed": len(pool["completed"]), "dropped": len(pool["dropped"])}, indent=2))
    return 0


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="oq-pipe", description="OpenTomo rolling-pool orchestrator and private ghfs issue bridge")
    ap.add_argument("--root", default=str(REPO_DEFAULT))
    ap.add_argument("--repo", default=None, help="GitHub owner/name (must be PRIVATE)")
    sub = ap.add_subparsers(dest="cmd", required=True)

    ap_priv = sub.add_parser("audit-private", help="verify target GitHub repo is PRIVATE and optional payload is leak-free")
    ap_priv.add_argument("--file", default=None)
    ap_priv.set_defaults(func=cmd_audit_private)

    sp_ghfs = sub.add_parser("ghfs", help="private GitHub Issue mirror via @ghfs/cli")
    gsub = sp_ghfs.add_subparsers(dest="ghfs_cmd", required=True)
    gsub.add_parser("init-labels").set_defaults(func=cmd_ghfs)
    gs = gsub.add_parser("sync")
    gs.add_argument("--full", action="store_true")
    gs.set_defaults(func=cmd_ghfs)
    ge = gsub.add_parser("execute")
    ge.add_argument("--run", action="store_true")
    ge.set_defaults(func=cmd_ghfs)
    gsub.add_parser("status").set_defaults(func=cmd_ghfs)

    sp_iss = sub.add_parser("issue", help="sanitized private GitHub Issue helpers")
    isub = sp_iss.add_subparsers(dest="issue_cmd", required=True)
    ipq = isub.add_parser("post-question")
    ipq.add_argument("question")
    ipq.add_argument("--sync", action="store_true")
    ipq.set_defaults(func=cmd_issue)
    ipa = isub.add_parser("post-audit")
    ipa.add_argument("--title", required=True)
    ipa.add_argument("--report", required=True)
    ipa.add_argument("--sync", action="store_true")
    ipa.set_defaults(func=cmd_issue)
    ic = isub.add_parser("comment")
    ic.add_argument("number", type=int)
    ic.add_argument("--body-file", required=True)
    ic.add_argument("--sync", action="store_true")
    ic.set_defaults(func=cmd_issue)

    sp_pool = sub.add_parser("pool", help="4-slot rolling pool (OpenRSI op-pipe pattern)")
    psub = sp_pool.add_subparsers(dest="pool_cmd", required=True)
    pi = psub.add_parser("init")
    pi.add_argument("--max-concurrency", type=int, default=4)
    pi.set_defaults(func=cmd_pool)
    psub.add_parser("scan").set_defaults(func=cmd_pool)
    pp = psub.add_parser("pop")
    pp.add_argument("--count", type=int, default=None)
    pp.add_argument("--prepare", action="store_true")
    pp.set_defaults(func=cmd_pool)
    pr = psub.add_parser("register")
    pr.add_argument("--track", required=True)
    pr.add_argument("--target", required=True)
    pr.add_argument("--profile", required=True)
    pr.add_argument("--worker-id", required=True)
    pr.add_argument("--work-dir", default="")
    pr.set_defaults(func=cmd_pool)
    pc = psub.add_parser("complete")
    pc.add_argument("--worker-id", default="")
    pc.add_argument("--track", default="")
    pc.add_argument("--target", default="")
    pc.add_argument("--outcome", default="completed")
    pc.set_defaults(func=cmd_pool)
    psub.add_parser("status").set_defaults(func=cmd_pool)
    return ap


def main() -> int:
    ap = build_parser()
    args = ap.parse_args()
    try:
        return args.func(args) or 0
    except core.OqError as exc:
        print(f"oq-pipe: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
