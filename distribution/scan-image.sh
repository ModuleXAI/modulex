#!/usr/bin/env bash
# Emit counts only. A raw report can contain the secret that triggered a rule.
set -euo pipefail
base=${1:?Pass the image archive path without .tar}
case "$(uname -m)" in
  x86_64) cpu=64bit; sha=c9504e6ff8184b91e8e7266c84ad8538f76347f1e5488e07cb083855883cd9a6 ;;
  aarch64) cpu=ARM64; sha=fd74c0251b136a68532f1cdbe38c3a52c2da1b4f11b0b81f643babfbc36ca595 ;;
  *) exit 1 ;;
esac
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
curl -fsSL --retry 3 "https://github.com/aquasecurity/trivy/releases/download/v0.77.0/trivy_0.77.0_Linux-$cpu.tar.gz" -o "$work/scan.tgz"
echo "$sha  $work/scan.tgz" | sha256sum -c -
tar -xzf "$work/scan.tgz" -C "$work" trivy
"$work/trivy" image --no-progress --timeout 15m --input "$base.tar" \
  --scanners vuln,secret --format json --output "$work/report.json"
jq '[.Results[]?.Vulnerabilities[]?.Severity] | group_by(.) | map({severity: .[0], count: length})' "$work/report.json"
python3 -B distribution/verify_scan.py "$work/report.json" "$base.tar"
jq -e '([.Results[]?.Vulnerabilities[]? | select(.Severity=="HIGH" or .Severity=="CRITICAL")] | length == 0)
  and (.Results | length > 0)' "$work/report.json"
"$work/trivy" image --quiet --input "$base.tar" --format cyclonedx --output "$base.cdx.json"
jq -e '.bomFormat == "CycloneDX" and (.components | length > 0)' "$base.cdx.json"
