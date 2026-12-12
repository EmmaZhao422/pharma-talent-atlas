#!/usr/bin/env python
"""Fail (exit 1) if committed or published data contains personal data or credentials.

    python scripts/audit_personal_data.py                 # everything the repo commits
    python scripts/audit_personal_data.py site/dist       # a built site (data/ + downloads/)
    python scripts/audit_personal_data.py --json report.json PATH ...

Default scope: data/snapshots, data/features, registry, tests/fixtures, probe/out, docs,
src/talent_atlas/resources. CI runs this on every push and again on the built site before
it is published. The detectors live in ``talent_atlas.privacy_audit``; reported values are
masked so that the CI log does not itself publish what it found.
"""

from __future__ import annotations

import argparse
import collections
import json
import sys
from pathlib import Path

from talent_atlas.privacy_audit import audit_paths

REPO = Path(__file__).resolve().parents[1]
DEFAULT_SCOPE = (
    "data/snapshots",
    "data/features",
    "registry",
    "tests/fixtures",
    "probe/out",
    "docs",
    "src/talent_atlas/resources",
    "README.md",
    "CLAUDE.md",
)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("paths", nargs="*", help="files or directories (default: committed data scope)")
    ap.add_argument("--json", dest="json_out", help="write the findings to this JSON file")
    ap.add_argument("--max-print", type=int, default=200, help="findings to print (all are counted)")
    args = ap.parse_args(argv)

    roots = [Path(p) for p in args.paths] if args.paths else [REPO / p for p in DEFAULT_SCOPE]
    missing = [str(r) for r in roots if not r.exists()]
    if args.paths and missing:
        print(f"audit: path(s) not found: {missing}", file=sys.stderr)
        return 2
    roots = [r for r in roots if r.exists()]
    findings = audit_paths(roots, base=REPO)
    by_kind = collections.Counter(f.kind for f in findings)
    by_file = collections.Counter(f.path for f in findings)
    if args.json_out:
        Path(args.json_out).write_text(
            json.dumps(
                {
                    "scanned": [str(r) for r in roots],
                    "n_findings": len(findings),
                    "by_kind": dict(sorted(by_kind.items())),
                    "by_file": dict(sorted(by_file.items())),
                    "findings": [f.__dict__ for f in findings],
                },
                indent=1,
                ensure_ascii=False,
            )
            + "\n",
            encoding="utf-8",
        )
    for f in findings[: args.max_print]:
        print(f)
    if len(findings) > args.max_print:
        print(f"... and {len(findings) - args.max_print} more")
    scope = ", ".join(str(r.relative_to(REPO)) if r.is_relative_to(REPO) else str(r) for r in roots)
    if findings:
        print(f"\naudit: FAILED, {len(findings)} finding(s) in {len(by_file)} file(s): {dict(by_kind)}")
        print(f"audit: scope was {scope}")
        return 1
    print(f"audit: OK, no personal data or credentials found in {scope}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
