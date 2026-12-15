"""Check Trivy results without printing potentially sensitive matches."""
import hashlib
import json
import sys
import tarfile
from pathlib import Path, PurePosixPath

# Anthropic 2.20.0 docstrings use {"type": "service_account"} without a key.
# Accept only the inspected bytes and single-line matches, never a whole directory.
SDK = "/opt/modulex/py/.venv/lib/python3.12/site-packages/anthropic/"
EXAMPLES = {
    SDK + "resources/beta/agents/agents.py": (
        "f7d107187044eac8972373872da16b548238d7440cb0b58b808f769638bdea6d", [106, 286, 592, 772]),
    SDK + "types/beta/agent_create_params.py": (
        "8f744d4903ad3e22c98e7c13af2342f4ff16e9212d02406948d8028bc391492a", [39]),
    SDK + "types/beta/agent_update_params.py": (
        "531a50702ef0f9e7fe8c65e33f753ee9fcb7a8066f8c7fed27f73c6cf3639d07", [27]),
    SDK + "types/beta/beta_managed_agents_agent.py": (
        "9e212c83ebc819a725610c8770806f0ebc44bf722d0ea4ed0d8f9f54c0cd8429", [46]),
    SDK + "types/beta/beta_managed_agents_session_agent.py": (
        "257e403b33ba42a56800f6ec34bb1c520cc5516f44ebe878900709623f0faf01", [42]),
    SDK + "types/beta/beta_managed_agents_session_thread_agent.py": (
        "01ae00c2bcc4afc89d0fdce91066399ba912284e0a3bd7520b62dbb8de576f9c", [41]),
}


def verify(report, image):
    needed = set()
    if not report.get("Results"):
        raise SystemExit("Empty image scan")
    for result in report["Results"]:
        for hit in result.get("Secrets", []):
            name = result["Target"]
            if (name not in EXAMPLES or hit["RuleID"] != "gcp-service-account"
                    or hit["StartLine"] != hit["EndLine"] or hit["StartLine"] not in EXAMPLES[name][1]):
                raise SystemExit("Unreviewed credential match in image")
            needed.add(name)
    if not needed:
        return
    found = set()
    with tarfile.open(image) as archive:
        manifest, = json.load(archive.extractfile("manifest.json"))
        for layer in manifest["Layers"]:
            with tarfile.open(fileobj=archive.extractfile(layer), mode="r|*") as entries:
                for entry in entries:
                    name = "/" + str(PurePosixPath(entry.name))
                    if name in needed:
                        if (name in found or not entry.isfile() or
                                hashlib.file_digest(entries.extractfile(entry), "sha256").hexdigest() != EXAMPLES[name][0]):
                            raise SystemExit("Review changed SDK documentation")
                        found.add(name)
    if found != needed:
        raise SystemExit("Cannot verify all matches against the image")
    print(f"Matched reviewed documentation in {len(found)} verified SDK files")


if __name__ == "__main__":
    verify(json.loads(Path(sys.argv[1]).read_text()), sys.argv[2])
