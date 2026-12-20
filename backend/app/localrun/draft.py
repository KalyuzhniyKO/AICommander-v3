"""Publish one fixed file to an owner-pinned public synthetic fixture only."""

import base64
import json
import os
import re
import subprocess

from ..execution import ExecutionError
from ..github_status import PublicGitHubStatus


def require(condition):
    if not condition:
        raise ExecutionError("Fixture delivery check failed")


class Draft:
    def __init__(self):
        self.repo = os.environ["PILOT_REPOSITORY"]
        self.base = os.environ["PILOT_BASE"]
        require(re.fullmatch(r"[A-Za-z0-9-]+/aicommander-inventory-fixture", self.repo))
        require(re.fullmatch("[0-9a-f]{40}", self.base))
        self.reader = PublicGitHubStatus(
            self.repo,
            expected_checks=tuple(os.environ["PILOT_CHECKS"].split(",")),
            expected_app_id=15368,
        )

    def api(self, path, payload=None):
        binary = os.environ["PILOT_GH"]
        require(os.path.isabs(binary))
        cmd = [binary, "api", "--hostname", "github.com", f"repos/{self.repo}/{path}"]
        if payload is not None:
            cmd.extend(["--method", "POST", "--input", "-"])
        result = subprocess.run(
            cmd,
            input=json.dumps(payload).encode() if payload is not None else b"",
            capture_output=True,
            timeout=25,
            check=True,
            env=dict(
                HOME=os.environ["HOME"],
                PATH="/usr/bin:/bin",
                GH_PROMPT_DISABLED="1",
                GH_NO_UPDATE_NOTIFIER="1",
            ),
        )
        return json.loads(result.stdout)

    def current(self):
        require(self.api("git/ref/heads/main")["object"]["sha"] == self.base)

    def publish(self, manifest, content):
        self.current()
        original = self.api("contents/inventory.py?ref=" + self.base)
        require(
            original["type"] == "file"
            and original["encoding"] == "base64"
            and base64.b64decode(original["content"])
            == b"def receive(stock, quantity):\n    return stock - quantity\n"
        )
        tree = self.api("git/commits/" + self.base)["tree"]["sha"]
        updated = self.api(
            "git/trees",
            dict(
                base_tree=tree,
                tree=[
                    dict(
                        path="inventory.py", mode="100644", type="blob", content=content
                    )
                ],
            ),
        )
        head = self.api(
            "git/commits",
            dict(
                message="Fix synthetic inventory receipt",
                tree=updated["sha"],
                parents=[self.base],
            ),
        )["sha"]
        branch = "codex/inventory-" + manifest[:20]
        self.api("git/refs", dict(ref="refs/heads/" + branch, sha=head))
        self.current()
        pr = self.api(
            "pulls",
            dict(
                title="Fix synthetic inventory receipt",
                base="main",
                head=branch,
                draft=True,
                body="Reviewed QA manifest SHA-256 " + manifest,
            ),
        )
        require(
            pr["draft"] is True
            and pr["head"]["sha"] == head
            and pr["base"]["sha"] == self.base
        )
        return dict(
            repository=self.repo,
            base=self.base,
            head=head,
            number=pr["number"],
            manifest=manifest,
        )

    def check(self, record):
        require(record["repository"] == self.repo and record["base"] == self.base)
        self.current()
        result = self.reader.snapshot(record["number"])
        require(
            result["head_sha"] == record["head"]
            and result["pull_state"] == "open"
            and result["draft"] is True
        )
        pr = self.api("pulls/" + str(record["number"]))
        require(
            pr["base"]["ref"] == "main"
            and pr["base"]["sha"] == self.base
            and pr["head"]["sha"] == record["head"]
            and pr["draft"] is True
            and pr["state"] == "open"
        )
        return result
