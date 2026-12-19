"""Send a text-only film brief to an explicitly configured Blender Director Codex Cloud environment."""
import argparse
import os
import shutil
import subprocess
import sys


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--env", default=os.getenv("BLENDER_DIRECTOR_CLOUD_ENV"))
    parser.add_argument("--branch", default="main")
    parser.add_argument("--brief", help="Plain text, or read from standard input")
    args = parser.parse_args()
    if not args.env:
        parser.error("Connect the private Blender Director repository to Codex Cloud first. Use its environment ID.")
    cli = shutil.which("codex")
    if not cli:
        parser.error("Codex CLI unavailable. Open the connected repository in a Codex Cloud chat.")
    if args.brief is None and sys.stdin.isatty():
        parser.error("Supply --brief or pipe a plain text brief on stdin")
    text = (args.brief if args.brief is not None else sys.stdin.read()).strip()
    if not text or len(text.encode()) > 64000:
        parser.error("Supply a nonempty text-only brief up to 64 KB")
    prompt = (
        "Use the Blender Director project in this cloud environment. Read AGENTS.md and "
        "blender-director/SKILL.md. Work inside this cloud workspace and use available "
        "subagents for independent tasks. Follow the user's scope. Preserve checkpoints "
        "and provide links to the result. If the toolkit is unavailable, explain the missing "
        "setup. Do not assume access to a local Mac, buy services, or publish files externally.\n\n"
        "User's film brief follows.\n" + text
    )
    # One submission only. Do not retry automatically if the response was lost.
    result = subprocess.run([cli, "cloud", "exec", "--env", args.env, "--branch", args.branch, prompt])
    if result.returncode:
        sys.exit("Cloud submission was not confirmed. Check the cloud task list before retrying.")
    print("Check the returned cloud task and confirm it has started with the required inputs.")


if __name__ == "__main__":
    main()
