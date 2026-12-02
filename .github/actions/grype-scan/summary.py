"""Prints a Markdown summary of a Grype JSON report: findings and fixable findings per severity."""
import collections
import json
import sys

matches = json.load(open(sys.argv[1]))["matches"]
count = collections.Counter(m["vulnerability"]["severity"] for m in matches)
fixed = collections.Counter(
    m["vulnerability"]["severity"] for m in matches if m["vulnerability"].get("fix", {}).get("state") == "fixed"
)

print("### Grype scan")
print("| Severity | Findings | Fix available |")
print("|---|---|---|")
for severity in ["Critical", "High", "Medium", "Low", "Negligible", "Unknown"]:
    print(f"| {severity} | {count.get(severity, 0)} | {fixed.get(severity, 0)} |")
print(f"\nTotal: {len(matches)}. Full table in the `grype-report` artifact and in the Security tab.")
