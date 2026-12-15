"""Prepare a dedicated, empty Railway environment from the ModuleX graph."""
from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def install(project, environment, *, execute=subprocess.run, confirm=input):
    if not re.fullmatch(r"[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}", project):
        raise ValueError("Supply the new Railway project ID")
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,62}", environment):
        raise ValueError("Check the environment name or ID")
    target = ["--project", project, "--environment", environment]

    def railway(*args):
        # The IaC SDK uses the shell's "_" as the CLI executable. When this
        # script inherits a Python path there, let the SDK resolve railway on PATH.
        env = os.environ.copy()
        env.pop("_", None)
        execute(["railway", *args, *target], cwd=ROOT, check=True, env=env)

    # Use the default redacted plan. Never request variable values or approve deletions.
    railway("config", "plan")
    print("Only continue for a new, empty project. Check the plan for one service and one volume.")
    print("Railway will bill the selected workspace and create a public HTTPS address.")
    if confirm("Type the project ID to apply the plan ").strip() != project:
        raise ValueError("Cancelled before applying the plan")
    railway("config", "apply", "--yes")
    railway("domain", "--service", "modulex", "--port", "8080")
    # Railway injects the generated domain at deployment time.
    railway("redeploy", "--service", "modulex", "--from-source", "--yes")
    print("After deployment, set MODULEX_ADMIN_EMAIL and MODULEX_ADMIN_PASSWORD in the service Variables tab. Redeploy, sign in, then remove both and redeploy.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("project", help="ID of a new, empty Railway project with GitHub access")
    parser.add_argument("--environment", default="production")
    args = parser.parse_args()
    if not sys.stdin.isatty() or not sys.stdout.isatty():
        parser.error("Use an interactive operator terminal")
    try:
        install(args.project, args.environment)
    except (KeyboardInterrupt, EOFError):
        sys.exit("Cancelled. Review project state before retrying.")
    except ValueError as error:
        sys.exit(str(error))
    except (OSError, subprocess.CalledProcessError):
        sys.exit("Railway step failed. Inspect the project before retrying. See docs/hosting.md.")
