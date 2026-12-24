"""Non-interactive Git access for acquisition and inspection."""

import os
import re
import shutil
import subprocess
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Timer

from repomentor.core.config import Settings
from repomentor.core.errors import AnalysisError
from repomentor.repositories.network import public_addresses

GITHUB = re.compile(
    r"https://github\.com/([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+?)(?:\.git)?/?",
    re.IGNORECASE,
)
COMMIT_SHA = re.compile(r"[a-fA-F0-9]{40}")
PUBLIC_REF = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_./-]{0,199}")


class RevisionError(AnalysisError):
    """The remote answered but the requested ref cannot be selected."""


def github_identity(url: str) -> str | None:
    match = GITHUB.fullmatch(url)
    if not match or any(part in {".", ".."} for part in match.groups()):
        return None
    return f"github.com/{match[1].lower()}/{match[2].lower()}"


def valid_public_revision(ref: str) -> bool:
    return bool(
        PUBLIC_REF.fullmatch(ref)
        and ".." not in ref
        and all(
            part and not part.startswith(".") and not part.endswith((".", ".lock"))
            for part in ref.split("/")
        )
        and (not ref.startswith("refs/") or ref.startswith(("refs/heads/", "refs/tags/")))
    )


def remote_commit(root: Path, timeout: int, url: str, ref: str) -> str:
    identity = github_identity(url)
    if not identity or not valid_public_revision(ref):
        raise RevisionError("Use a public GitHub URL and a branch, tag, or full commit SHA.")
    if COMMIT_SHA.fullmatch(ref):
        return ref.lower()
    names = (
        (ref,)
        if ref.startswith("refs/") or ref == "HEAD"
        else (
            f"refs/heads/{ref}",
            f"refs/tags/{ref}",
        )
    )
    raw = Git(root, timeout).run(
        "ls-remote",
        "--",
        f"https://{identity}.git",
        *names,
        *(f"{name}^{{}}" for name in names if name.startswith("refs/tags/")),
    )
    matches = {}
    for line in raw.decode("utf-8", errors="replace").splitlines():
        sha, _, name = line.partition("\t")
        if COMMIT_SHA.fullmatch(sha):
            matches[name] = sha.lower()
    found = [name for name in names if name in matches]
    if not found:
        raise RevisionError("The requested branch or tag was not found.")
    if len(found) != 1:
        raise RevisionError(
            "Both a branch and a tag match. Prefix the name with refs/heads/ or refs/tags/."
        )
    return matches.get(found[0] + "^{}", matches[found[0]])


class Git:
    def __init__(self, root: Path, timeout: int) -> None:
        self.root = root
        self.timeout = timeout

    def command(self, args: tuple[str, ...]) -> tuple[list[str], dict[str, str]]:
        program = "git.exe" if os.name == "nt" else "git"
        executable = next(
            (
                found
                for entry in os.get_exec_path()
                if Path(entry).is_absolute()
                if (found := shutil.which(str(Path(entry) / program)))
            ),
            None,
        )
        if executable is None:
            raise AnalysisError("Git is required. Install Git and make it available on PATH.")
        env = {k: v for k, v in os.environ.items() if not k.upper().startswith("GIT_")}
        env.update(
            GIT_CONFIG_NOSYSTEM="1",
            GIT_CONFIG_GLOBAL=os.devnull,
            GIT_TERMINAL_PROMPT="0",
            GIT_OPTIONAL_LOCKS="0",
            GIT_NO_REPLACE_OBJECTS="1",
            GIT_NO_LAZY_FETCH="1",
            GIT_CEILING_DIRECTORIES=str(self.root.parent),
        )
        remote = args[0] in {"clone", "fetch", "ls-remote"}
        pinned: list[str] = []
        if remote:
            for key in tuple(env):
                if key.upper().endswith("_PROXY") or key.upper() == "SSLKEYLOGFILE":
                    env.pop(key)
            env.update(
                HOME=str(self.root),
                USERPROFILE=str(self.root),
                CURL_HOME=str(self.root),
                NETRC=os.devnull,
            )
            ips = ",".join(f"[{ip}]" if ":" in ip else ip for ip in public_addresses("github.com"))
            pinned = [
                "-c",
                f"http.curloptResolve=github.com:443:{ips}",
                "-c",
                "http.proxy=",
                "-c",
                "http.sslVerify=true",
            ]
        command = [
            executable,
            "--no-pager",
            "-c",
            f"core.hooksPath={os.devnull}",
            "-c",
            "core.fsmonitor=false",
            "-c",
            "core.longpaths=true",
            "-c",
            "credential.helper=",
            "-c",
            "fetch.unpackLimit=1",
            "-c",
            "protocol.allow=never",
            "-c",
            "protocol.https.allow=always" if remote else "protocol.https.allow=never",
            "-c",
            "http.followRedirects=false",
            *pinned,
            "-C",
            str(self.root),
            *args,
        ]
        return command, env

    def prefix(self, *args: str, limit: int) -> tuple[bytes, bool]:
        """Bound stdout even for a single extremely large tree."""
        command, env = self.command(args)
        with subprocess.Popen(
            command,
            cwd=Path(command[0]).parent,
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
        ) as process:
            timer = Timer(self.timeout, process.kill)
            timer.start()
            try:
                assert process.stdout is not None
                data = process.stdout.read(limit + 1)
                if len(data) > limit:
                    process.kill()
                    return data[:limit], True
                if process.wait() != 0:
                    raise AnalysisError(f"Git {args[0]} failed or exceeded its time limit.")
                return data, False
            finally:
                timer.cancel()

    def run(self, *args: str, optional: bool = False, payload: bytes | None = None) -> bytes:
        command, env = self.command(args)
        try:
            result = subprocess.run(
                command,
                input=payload,
                stdin=subprocess.DEVNULL if payload is None else None,
                capture_output=True,
                cwd=Path(command[0]).parent,
                env=env,
                timeout=self.timeout,
                check=False,
            )
        except subprocess.TimeoutExpired:
            raise AnalysisError(f"Git {args[0]} exceeded {self.timeout} seconds.") from None
        except OSError:
            raise AnalysisError("Git could not be started.") from None
        if result.returncode and not optional:
            raise AnalysisError(
                f"Git {args[0]} failed. Check repository access, integrity, or revision."
            )
        return result.stdout if result.returncode == 0 else b""

    def revision(self, ref: str) -> str:
        if not re.fullmatch(r"[A-Za-z0-9_./@^~{}-]+", ref) or ref.startswith("-"):
            raise AnalysisError("Use a Git branch, tag, or commit identifier.")
        value = self.run("rev-parse", "--verify", "--end-of-options", f"{ref}^{{commit}}")
        return value.decode("ascii").strip()


def detect_git(root: Path, settings: Settings) -> Git | None:
    if (root / ".git").exists() or ((root / "HEAD").is_file() and (root / "objects").is_dir()):
        return Git(root, settings.git_timeout)
    return None


@contextmanager
def acquire(
    source: str | Path, settings: Settings, *, revision: str | None = None
) -> Iterator[tuple[Path, str | None]]:
    value = str(source)
    if "://" in value:
        identity = github_identity(value)
        if identity is None:
            raise AnalysisError("Remote sources must be public HTTPS GitHub repository URLs.")
        with TemporaryDirectory(prefix="repomentor-") as directory:
            parent = Path(directory)
            yield (
                clone_public(
                    value,
                    parent,
                    settings,
                    revision=revision,
                    blob_limit=settings.max_file_bytes + 1 if revision else None,
                ),
                identity,
            )
        return

    try:
        root = Path(source).resolve(strict=True)
    except (OSError, RuntimeError):
        raise AnalysisError(
            "Local repository directory does not exist or is inaccessible."
        ) from None
    if not root.is_dir():
        raise AnalysisError("Local source must be a directory.")
    yield root, None


def clone_public(
    url: str,
    parent: Path,
    settings: Settings,
    *,
    revision: str | None = None,
    blob_limit: int | None = None,
) -> Path:
    """Fetch only the requested ref into a bare repository with disabled lazy fetching."""
    identity = github_identity(url)
    if identity is None:
        raise AnalysisError("Remote sources must be public HTTPS GitHub repository URLs.")
    if revision is not None:
        revision = remote_commit(parent, settings.git_timeout, url, revision)
    if revision is None and blob_limit is None:
        Git(parent, settings.clone_timeout).run(
            "clone",
            "--quiet",
            "--bare",
            "--no-tags",
            "--single-branch",
            f"--filter=blob:limit={settings.max_file_bytes + 1}",
            "--depth",
            str(settings.clone_depth),
            "--template=",
            "--",
            f"https://{identity}.git",
            "repo",
        )
        return parent / "repo"
    Git(parent, settings.git_timeout).run("init", "--quiet", "--bare", "--template=", "repo")
    root = parent / "repo"
    git = Git(root, settings.clone_timeout)
    git.run("remote", "add", "origin", f"https://{identity}.git")
    filters = (
        ()
        if blob_limit is None
        else (f"--filter=blob:limit={blob_limit}" if blob_limit else "--filter=blob:none",)
    )
    git.run(
        "fetch",
        "--quiet",
        "--no-tags",
        "--no-recurse-submodules",
        "--no-auto-maintenance",
        f"--depth={settings.clone_depth}",
        *filters,
        "origin",
        revision or "HEAD",
    )
    fetched = git.revision("FETCH_HEAD")
    if revision is not None and fetched != revision:
        raise RevisionError("Git supplied a different revision than requested.")
    git.run("update-ref", "HEAD", fetched)
    return root
