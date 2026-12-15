"""Offline release checks with fake metadata, a synthetic image digest and Docker Compose config."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tarfile
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "distribution"))
import private_registry as registry
import public_registry as public
import release
import verify_scan


class Distribution(unittest.TestCase):
    def test_fail_closed(self):
        repository = {"id": registry.REPO_ID, "private": True, "visibility": "private"}
        package = {"id": registry.PACKAGE_ID, "owner": {"id": registry.OWNER_ID}, "name": "modulex",
                   "package_type": "container", "repository": repository, "visibility": "private"}
        with patch.object(registry, "api", side_effect=[repository, package]):
            self.assertEqual(registry.guard(), package)
        with patch.object(registry, "api", side_effect=[repository, {**package, "repository": None}]):
            self.assertEqual(registry.guard()["id"], registry.PACKAGE_ID)
        for entries in (
            [{**repository, "private": False}],
            [{**repository, "id": 1}],
            [repository, {**package, "visibility": "public"}],
            [repository, {**package, "visibility": "internal"}],
            [repository, {**package, "repository": {"id": 1}}],
            [repository, {**package, "owner": {"id": 1}}],
            [repository, {**package, "id": 1, "repository": None}],
            [repository, None],
        ):
            with (
                patch.object(registry, "api", side_effect=entries),
                patch("urllib.request.urlopen"),
                self.assertRaises(SystemExit),
            ):
                registry.guard()
        with patch("urllib.request.urlopen"), self.assertRaises(SystemExit):
            registry.verify_anonymous_denied()

    def test_release_revision(self):
        metadata = [{"prerelease": True, "draft": False, "target_commitish": "release"}, {"sha": "release"}]
        changes = {"status": "ahead", "files": [{"filename": "distribution/private_registry.py"},
                                                {"filename": "Formula/modulex.rb"}, {"filename": "README.md"}]}
        with patch.object(registry, "api", side_effect=[*metadata, changes]):
            self.assertEqual(registry.release_revision("main"), "release")
        for entry in ({"filename": "Dockerfile"}, {"filename": "docs/guide.md", "previous_filename": "py/main.py"}):
            with (
                patch.object(registry, "api", side_effect=[*metadata, {**changes, "files": [entry]}]),
                self.assertRaises(SystemExit),
            ):
                registry.release_revision("main")

    def test_public_package_requires_public_identity(self):
        repo = {"id": registry.REPO_ID, "private": False, "visibility": "public"}
        package = {"id": registry.PACKAGE_ID, "owner": {"id": registry.OWNER_ID}, "name": "modulex",
                   "package_type": "container", "repository": repo, "visibility": "public"}
        with patch.object(registry, "api", side_effect=[repo, package]):
            self.assertEqual(public.public_package(), package)
        for metadata in ([repo, {**package, "visibility": "private"}],
                         [repo, {**package, "id": 1}], [repo, {**package, "repository": {"id": 1}}],
                         [{**repo, "private": True}]):
            with patch.object(registry, "api", side_effect=metadata), self.assertRaises(SystemExit):
                public.public_package()

    def test_public_build_must_be_trusted_and_current(self):
        repo = {"id": registry.REPO_ID}
        sha = "a" * 40
        build = {"repository": repo, "head_repository": repo, "path": ".github/workflows/build-images.yml",
                 "head_branch": "main", "event": "push", "conclusion": "success", "head_sha": sha}
        for change in ({"head_repository": {"id": 1}}, {"event": "pull_request"}, {"head_branch": "my-branch"},
                       {"path": "other.yml"}, {"head_sha": "fake"}, {"conclusion": "failure"}):
            with self.assertRaises(SystemExit), patch("subprocess.run") as command:
                public.verify_run({**build, **change}, sha)
            command.assert_not_called()
        with patch("subprocess.run") as command, patch("subprocess.check_output") as diff:
            diff.return_value = b"README.md\0distribution/public_registry.py\0"
            self.assertEqual(public.verify_run(build, sha), sha)
            command.assert_called_once_with(["git", "merge-base", "--is-ancestor", sha, sha], check=True)
            for name in (b"Dockerfile", b"VERSION", b"cli/modulex.py", b"distribution/release.py",
                         b"web/app/example.ts", b".github/workflows/build-images.yml"):
                diff.return_value = name + b"\0"
                with self.assertRaises(SystemExit):
                    public.verify_run(build, sha)

    def test_secret_scan_rejects_other_matches(self):
        name = next(iter(verify_scan.EXAMPLES))
        line = verify_scan.EXAMPLES[name][1][0]
        match = {"RuleID": "gcp-service-account", "StartLine": line, "EndLine": line}
        for path, diff in ((name, {"RuleID": "new-rule"}), ("outside", {}), (name, {"EndLine": line + 1}),
                           (name, {"StartLine": 1, "EndLine": 1})):
            with self.subTest(path=path, diff=diff), self.assertRaises(SystemExit):
                verify_scan.verify({"Results": [{"Target": path, "Secrets": [{**match, **diff}]}]}, None)
        with self.assertRaises(SystemExit):
            verify_scan.verify({"Results": []}, None)

    def test_release(self):
        digest = "sha256:" + "a" * 64
        for value in ("latest", "", "sha256:abc", digest + "\n    privileged: true"):
            with self.assertRaises(ValueError):
                release.compose(value)
        with tempfile.TemporaryDirectory() as folder:
            work = Path(folder)
            one = work / "one"
            two = work / "two"
            release.assets(one, digest)
            release.assets(two, digest)
            for path in one.iterdir():
                self.assertEqual(path.read_bytes(), (two / path.name).read_bytes())
            launcher = next(one.glob("*.tar.gz"))
            self.assertIn(release.checksum(launcher), (one / "modulex.rb").read_text())
            with tarfile.open(launcher) as archive:
                self.assertTrue(all(m.isfile() and m.uid == m.gid == m.mtime == 0 for m in archive))
                self.assertEqual(len(archive.getmembers()), 8)
                archive.extractall(work, filter="data")
            unpacked = work / release.PREFIX
            self.assertIn("/blob/main/docs/install.md", (unpacked / "README.txt").read_text())
            cli = unpacked / "bin/modulex"
            self.assertEqual(subprocess.check_output([cli, "--version"], text=True).strip(), "ModuleX " + release.VERSION)
            self.assertEqual((unpacked / "IMAGE").read_text().strip(), release.reference(digest))
            env = {k: v for k, v in os.environ.items() if not k.startswith("COMPOSE_")}
            env["MODULEX_PORT"] = "19001"
            env["PUBLIC_URL"] = "https://unrelated.example.org"
            env["LOCAL_MODEL_ID"] = "unrelated"
            model = json.loads(subprocess.check_output(
                ["docker", "compose", "--env-file", os.devnull, "-p", "mx", "-f", str(one / "compose.yaml"),
                 "config", "--format", "json"], cwd=work, env=env))
            app = model["services"]["modulex"]
            self.assertEqual(app["image"], release.reference(digest))
            self.assertNotIn("build", app)
            self.assertEqual(app["ports"][0]["host_ip"], "127.0.0.1")
            self.assertEqual(app["ports"][0]["published"], "19001")
            self.assertEqual(app["environment"], {"PUBLIC_URL": "http://localhost:19001"})
            self.assertEqual(app["volumes"][0]["target"], "/data")
            self.assertEqual(app["cap_drop"], ["ALL"])
            self.assertIn("no-new-privileges:true", app["security_opt"])


if __name__ == "__main__":
    unittest.main()
