#!/usr/bin/env python3
"""Reject fixable severe CVEs and any secrets; keep all findings in artifacts."""
import json
import sys
from pathlib import Path

report = json.loads(Path(sys.argv[1]).read_text())
if not report.get("SchemaVersion") or "Results" not in report:
    raise SystemExit("Missing or invalid Trivy report; release blocked")
fixable = []
unfixed = []
secrets = 0
for result in report["Results"] or []:
    secrets += len(result.get("Secrets") or [])
    for vulnerability in result.get("Vulnerabilities") or []:
        if vulnerability.get("Severity") not in {"HIGH", "CRITICAL"}:
            continue
        item = (vulnerability.get("VulnerabilityID"), vulnerability.get("PkgName"), result.get("Target", ""), vulnerability.get("InstalledVersion", ""), vulnerability.get("FixedVersion") or "no-fix")
        (fixable if vulnerability.get("FixedVersion") else unfixed).append(item)
print(f"Fixable HIGH/CRITICAL: {len(fixable)}, unfixed HIGH/CRITICAL: {len(unfixed)}, secrets: {secrets}")
for item in fixable:
    print("BLOCK:", *item)
for item in unfixed:
    print("REVIEW:", *item)
if fixable or secrets:
    raise SystemExit(1)
