"""Summarize structure and classification from the shared inventory."""

from collections import Counter
from pathlib import PurePosixPath

from repomentor.core.models import FileRecord, Structure


def summarize(files: tuple[FileRecord, ...]) -> Structure:
    directories = {
        str(parent)
        for file in files
        for parent in PurePosixPath(file.path).parents
        if parent != PurePosixPath(".")
    }
    return Structure(
        files=len(files),
        directories=len(directories),
        total_bytes=sum(file.size_bytes for file in files),
        counted_text_lines=sum(file.lines or 0 for file in files),
        languages=dict(sorted(Counter(file.language for file in files).items())),
        roles=dict(sorted(Counter(file.role for file in files).items())),
        file_status=dict(sorted(Counter(file.status for file in files).items())),
        max_depth=max((file.path.count("/") for file in files), default=0),
    )
