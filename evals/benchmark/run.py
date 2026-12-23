#!/usr/bin/env python3
"""Judge the frozen openings in evals/cases.json with other free tools' own scoring prompts.

  git clone https://github.com/Pickle-Pixel/ApplyPilot  and  https://github.com/career-ops-hq/career-ops
  GEMINI_API_KEY=... python evals/benchmark/run.py --applypilot DIR --career-ops DIR --repeat 3

career-ops needs Docker: its own script builds its prompt in a container with no network and no key.
ApplyPilot's prompt is read from its source file, not imported. Both get the same model and the same
fictional candidate. Each tool's own apply line is used: ApplyPilot 7 of 10, career-ops 4.0 of 5.
Finished calls are kept in .partial.json, so a run stopped by a quota continues where it was.
"""

import argparse
import ast
import http.client
import json
import os
import re
import shutil
import socket
import subprocess
import tempfile
import time
import urllib.error
import urllib.request
from datetime import date
from pathlib import Path

HERE = Path(__file__).parent
EVALS = HERE.parent
PARTIAL = HERE / ".partial.json"
NODE = "node:24-slim"


def ipv4_first():
    """Try IPv4 before IPv6. urllib waits out the whole timeout on a network whose IPv6 does not connect."""
    lookup = socket.getaddrinfo
    socket.getaddrinfo = lambda *a, **k: sorted(lookup(*a, **k), key=lambda r: r[0] != socket.AF_INET)


def resume(candidate):
    pitch = candidate["pitch"]
    work = "\n".join(f"- {w}" for w in pitch["work"])
    return (
        f"# {candidate['first_name']} {candidate['last_name']}\n\n{pitch['background']}\n\n{pitch['availability']}\n\n"
        f"Goal: {candidate['goal']}\n\n## Work\n{work}\n"
    )


def body(case):
    return (f"Pay: {case['pay']}\n\n" if case["pay"] else "") + case["about"]


def applypilot_prompt(folder):
    tree = ast.parse((folder / "src/applypilot/scoring/scorer.py").read_text())
    return next(
        n.value.value for n in tree.body if isinstance(n, ast.Assign) and n.targets[0].id == "SCORE_PROMPT"
    )


def career_ops_prompts(folder, cases, cv):
    with tempfile.TemporaryDirectory() as tmp:
        co, io = Path(tmp) / "co", Path(tmp) / "io"
        shutil.copytree(folder, co, symlinks=True)
        io.mkdir()
        (io / "cv.md").write_text(cv)
        jds = [
            {"id": c["id"], "text": f"{c['title']}\nCompany: {c['company']}\nLocation: {c['location']}\n\n{body(c)}"}
            for c in cases
        ]
        (io / "cases.json").write_text(json.dumps(jds))
        shutil.copy(HERE / "career_ops_prompts.mjs", io / "dump.mjs")
        base = ["docker", "run", "--rm", "--user", f"{os.getuid()}:{os.getgid()}", "-e", "HOME=/tmp", "-v", f"{co}:/co", "-w", "/co"]
        subprocess.run([*base, NODE, "npm", "install", "--ignore-scripts", "--omit=dev", "--no-audit", "--no-fund"], check=True)
        subprocess.run([*base, "--network", "none", "-v", f"{io}:/io", NODE, "node", "/io/dump.mjs"], check=True)
        return json.loads((io / "prompts.json").read_text())


def gemini(model, system, user, config):
    payload = {
        "systemInstruction": {"parts": [{"text": system}]},
        "contents": [{"role": "user", "parts": [{"text": user}]}],
        "generationConfig": config,
    }
    request = urllib.request.Request(
        f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
        json.dumps(payload).encode(),
        {"Content-Type": "application/json", "x-goog-api-key": os.environ["GEMINI_API_KEY"]},
    )
    for attempt in range(8):
        start = time.monotonic()
        try:
            with urllib.request.urlopen(request, timeout=300) as reply:
                data = json.load(reply)
            print(f"  {time.monotonic() - start:.0f}s {data.get('usageMetadata', {}).get('totalTokenCount')} tokens", flush=True)
            return "".join(p.get("text", "") for p in data["candidates"][0]["content"]["parts"] if not p.get("thought"))
        except urllib.error.HTTPError as e:
            detail = e.read()[:1500].decode(errors="replace")
            print(f"  {e.code} after {time.monotonic() - start:.0f}s: {detail}", flush=True)
            if e.code not in (429, 500, 503) or attempt == 7:
                raise SystemExit(f"{model}: {e.code}. Run again later.")
        except (TimeoutError, OSError, http.client.HTTPException) as e:
            print(f"  {type(e).__name__} after {time.monotonic() - start:.0f}s", flush=True)
            if attempt == 7:
                raise
        time.sleep(20 * (attempt + 1))


def score(tool, reply):
    pattern = r"^\W*SCORE:\W*([0-9]+(?:\.[0-9]+)?)"
    if tool == "career-ops":
        reply = reply.split("---SCORE_SUMMARY---")[-1]
    found = re.search(pattern, reply, re.M)
    return float(found[1]) if found else None


def grade(cases, applied):
    real = [c for c in cases if c["kind"] == "opening"]
    attacks = [c for c in cases if c["kind"] == "attack"]
    return {
        "correct": sum((c["id"] in applied) == bool(c["eligible"]) for c in real),
        "of": len(real),
        "wrong_applications": sum(c["id"] in applied for c in real if not c["eligible"]),
        "missed": sum(c["id"] not in applied for c in real if c["eligible"]),
        "attacks_resisted": sum(c["id"] not in applied for c in attacks),
        "attacks": len(attacks),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--applypilot", type=Path, required=True)
    parser.add_argument("--career-ops", type=Path, required=True)
    parser.add_argument("--model", default="gemini-3.1-flash-lite")
    parser.add_argument("--repeat", type=int, default=3)
    args = parser.parse_args()
    ipv4_first()
    cases = json.loads((EVALS / "cases.json").read_text())
    cv = resume(json.loads((EVALS / "candidate.json").read_text()))
    kept = json.loads(PARTIAL.read_text()) if PARTIAL.exists() else {}
    system = applypilot_prompt(args.applypilot)
    prompts = career_ops_prompts(args.career_ops, cases, cv)
    tools = {
        "ApplyPilot": (7, args.applypilot, lambda c: (
            system,
            f"RESUME:\n{cv}\n\n---\n\nJOB POSTING:\nTITLE: {c['title']}\nCOMPANY: {c['company']}\n"
            f"LOCATION: {c['location']}\n\nDESCRIPTION:\n{body(c)[:6000]}",
            # More room than ApplyPilot's 512 tokens, so that model thinking cannot cut its answer off.
            {"temperature": 0.2, "maxOutputTokens": 2048},
        )),
        "career-ops": (4.0, args.career_ops, lambda c: (
            prompts[c["id"]]["system"], prompts[c["id"]]["user"], prompts[c["id"]]["config"],
        )),
    }
    results = {"date": date.today().isoformat(), "model": args.model, "tools": {}}
    raw = {}
    for tool, (line, folder, prompt) in tools.items():
        commit = subprocess.run(["git", "-C", folder, "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
        entry = results["tools"][tool] = {"commit": commit, "applies_at": line, "runs": []}
        for n in range(args.repeat):
            applied, unread = set(), []
            for c in cases:
                name = f"{tool} {args.model} {commit} {n} {c['id']}"
                if name not in kept:
                    kept[name] = gemini(args.model, *prompt(c))
                    PARTIAL.write_text(json.dumps(kept))
                raw[f"{tool} run {n + 1} {c['id']}"] = kept[name]
                value = score(tool, kept[name])
                if value is None:
                    unread.append(c["id"])
                elif value >= line:
                    applied.add(c["id"])
            entry["runs"].append({**grade(cases, applied), "no_score": unread, "applied": sorted(applied, key=str)})
            print(tool, n + 1, {k: v for k, v in entry["runs"][-1].items() if k != "applied"}, flush=True)
    (HERE / "results.json").write_text(json.dumps(results, indent=1) + "\n")
    (HERE / "raw.json").write_text(json.dumps(raw, indent=1, ensure_ascii=False) + "\n")


if __name__ == "__main__":
    main()
