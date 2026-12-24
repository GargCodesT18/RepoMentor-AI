"""Compute path change frequencies over a bounded first-parent commit window."""

import os
from collections import Counter

from repomentor.core.models import History
from repomentor.repositories.git import Git
from repomentor.repositories.inventory import safe_path


def analyze(git: Git, revision: str, limit: int) -> History | None:
    if not limit:
        return None
    revisions = (
        git.run(
            "rev-list",
            "--first-parent",
            f"--max-count={limit}",
            revision,
        )
        .decode("ascii")
        .splitlines()
    )
    shallow = git.run("rev-parse", "--is-shallow-repository").strip() == b"true"
    stream, truncated = git.prefix(
        "log",
        "--first-parent",
        "--diff-merges=first-parent",
        f"--max-count={limit}",
        "--name-only",
        "--format=%x00",
        "--no-ext-diff",
        "--no-textconv",
        "--no-renames",
        "--min-parents=1" if shallow else "--root",
        "--no-notes",
        "--no-show-signature",
        "-z",
        revision,
        limit=4_000_000,
    )
    counts: Counter[str] = Counter()
    for field in stream.split(b"\0")[:-1]:
        path = os.fsdecode(field.removeprefix(b"\n"))
        if path and safe_path(path):
            counts[path] += 1
    return History(
        limitations=("Path frequencies cover a bounded prefix of the Git log.",)
        if truncated
        else (),
        commits_analyzed=len(revisions),
        shallow=shallow,
        change_frequency=dict(sorted(counts.items())),
    )
