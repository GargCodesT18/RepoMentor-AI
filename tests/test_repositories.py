import os
import shutil
import subprocess
from pathlib import Path

import pytest

from repomentor.core.config import Settings
from repomentor.core.errors import AnalysisError
from repomentor.engine import analyze
from repomentor.repositories.git import Git, RevisionError, acquire, github_identity, remote_commit
from repomentor.repositories.inventory import safe_path

GIT = shutil.which("git")


def git(root: Path, *arguments: str) -> str:
    assert GIT
    return subprocess.check_output(
        [GIT, "-c", "core.longpaths=true", "-C", str(root), *arguments],
        text=True,
        encoding="utf-8",
    ).strip()


def test_remote_revision_peels_tags_and_rejects_ambiguous_names(tmp_path, monkeypatch) -> None:
    sha = "1" * 40
    tag = "2" * 40
    monkeypatch.setattr(
        Git,
        "run",
        lambda *_args: (
            f"{sha}\trefs/heads/release\n{tag}\trefs/tags/release\n{sha}\trefs/tags/release^{{}}\n"
        ).encode(),
    )
    url = "https://github.com/sample/project"
    assert remote_commit(tmp_path, 5, url, "refs/tags/release") == sha
    with pytest.raises(RevisionError, match="Both a branch and a tag"):
        remote_commit(tmp_path, 5, url, "release")
    with pytest.raises(RevisionError, match="not found"):
        remote_commit(tmp_path, 5, url, "unknown")


def test_paths_and_limits(tmp_path: Path) -> None:
    root = tmp_path / "repo"
    root.mkdir()
    (root / "main.py").write_text("raise RuntimeError('would execute')", encoding="utf-8")
    (root / "huge.py").write_bytes(b" " * 65)
    (root / "image.png").write_bytes(b"\0")
    (root / "fake.py").write_bytes(b"before\0after")
    (root / ".env.local").write_text("secret", encoding="utf-8")
    (root / "id_ed25519").write_text("secret", encoding="utf-8")
    (root / "node_modules").mkdir()
    (root / "node_modules" / "index.js").touch()
    (root / "nested").mkdir()
    (root / "nested" / ".git").mkdir()
    (root / "nested" / "nested.py").touch()
    paths = analyze(root, settings=Settings(max_file_bytes=64)).manifest.files
    assert {item.path: item.status for item in paths} == {
        "fake.py": "binary",
        "huge.py": "oversize",
        "image.png": "binary",
        "main.py": "included",
    }
    with pytest.raises(AnalysisError, match="entry limit"):
        analyze(root, settings=Settings(max_entries=1))
    with pytest.raises(AnalysisError, match="byte limit"):
        analyze(root, settings=Settings(max_total_bytes=1))
    for path in ["../out.py", "/out.py", "a\\b.py", "C:/x.py", "folder/.git/config", ".env"]:
        assert not safe_path(path)
    with pytest.raises(AnalysisError, match="Source roots"):
        analyze(root, settings=Settings(source_roots=("../outside",)))


def test_symlink_or_junction_is_excluded(tmp_path: Path) -> None:
    root = tmp_path / "repo"
    root.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "private.py").write_text("def private(): pass", encoding="utf-8")
    (root / "safe.py").touch()
    if os.name == "nt":
        result = subprocess.run(
            ["cmd.exe", "/d", "/c", "mklink", "/J", str(root / "alias"), str(outside)],
            capture_output=True,
            check=False,
        )
        if result.returncode:
            pytest.skip("Windows junction creation unavailable")
    else:
        (root / "alias").symlink_to(outside, target_is_directory=True)
    assert [item.path for item in analyze(root).manifest.files] == ["safe.py"]


@pytest.mark.skipif(GIT is None, reason="Git executable unavailable")
def test_revision_identity_and_history(tmp_path: Path) -> None:
    git(tmp_path, "init", "--template=")
    git(tmp_path, "config", "user.name", "RepoMentor Test")
    git(tmp_path, "config", "user.email", "test@example.invalid")
    git(tmp_path, "config", "commit.gpgsign", "false")
    git(tmp_path, "config", "core.autocrlf", "false")
    git(tmp_path, "remote", "add", "origin", "https://github.com/EXAMPLE/Foo.git")
    file = tmp_path / "old.py"
    file.write_bytes(b"def first(): pass\n")
    git(tmp_path, "add", "old.py")
    git(tmp_path, "commit", "-qm", "first")
    first_revision = git(tmp_path, "rev-parse", "HEAD")
    file.write_bytes(b"def second(): pass\n")
    git(tmp_path, "commit", "-qam", "second")
    head = analyze(tmp_path, revision="HEAD")
    file.write_bytes(b"def live(): pass\n")
    live = analyze(tmp_path)
    old = analyze(tmp_path, revision=first_revision)
    assert head.manifest.repository_id == live.manifest.repository_id == old.manifest.repository_id
    assert len({v.manifest.snapshot_id for v in (head, live, old)}) == 3
    assert (head.manifest.mode, live.manifest.mode) == ("commit", "worktree")
    assert head.manifest.revision == live.manifest.revision
    assert [v.symbols[1].qualified_name for v in (head, live, old)] == [
        "old.second",
        "old.live",
        "old.first",
    ]
    assert head.history is not None and head.history.commits_analyzed == 2
    assert head.history.change_frequency == {"old.py": 2}
    assert old.history is not None and old.history.change_frequency == {"old.py": 1}
    assert head.model_dump_json() == analyze(tmp_path, revision="HEAD").model_dump_json()
    assert analyze(tmp_path, settings=Settings(history_limit=0)).history is None
    with pytest.raises(AnalysisError, match="branch, tag, or commit"):
        analyze(tmp_path, revision="--help")
    assert file.read_bytes() == b"def live(): pass\n"


def test_remote_url_validation() -> None:
    assert github_identity("https://github.com/EXAMPLE/Foo.git") == "github.com/example/foo"
    for invalid in [
        "file:///tmp/repo",
        "ssh://github.com/example/repo",
        "https://example.com/repo",
        "https://token@github.com/example/repo",
        "https://github.com/example/repo?token=secret",
        "https://github.com/../repo",
    ]:
        with (
            pytest.raises(AnalysisError, match="public HTTPS GitHub"),
            acquire(invalid, Settings()),
        ):
            pytest.fail("Unsafe URL was accepted.")


def test_repository_state_and_credential_paths_are_excluded(tmp_path: Path) -> None:
    for name in (
        ".repomentor/data.json",
        ".ssh/data.txt",
        ".aws/config.json",
        "secrets.yaml",
        "Credentials.json",
    ):
        path = tmp_path / name
        path.parent.mkdir(exist_ok=True)
        path.write_text("private", encoding="utf-8")
    assert analyze(tmp_path).manifest.files == ()
