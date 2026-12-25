"""Bring untrusted code onto the machine safely.

Rules this module keeps:
  * Only github.com, and only through the zip download endpoint. We never run `git clone`,
    so repo hooks, submodules and git config tricks cannot touch us.
  * Nothing from the target is ever executed. Files are only read.
  * Size, file-count and path checks stop zip bombs and "zip slip" (paths that escape the folder).
"""
import io
import re
import stat
import zipfile
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

import httpx

from . import config

_NAME = r"[A-Za-z0-9][A-Za-z0-9._-]{0,99}"
_GITHUB_URL = re.compile(
    rf"^https://github\.com/(?P<owner>{_NAME})/(?P<repo>{_NAME}?)(?:\.git)?"
    r"(?:/tree/(?P<ref>[A-Za-z0-9._\-]{1,100})(?:/(?P<path>[A-Za-z0-9._\-/ ]{1,300}))?)?/?$"
)


class FetchError(Exception):
    """A problem the user can fix (bad link, repo too large, not found)."""


@dataclass
class GitHubTarget:
    owner: str
    repo: str
    ref: str = ""
    subpath: str = ""

    @property
    def label(self) -> str:
        tail = f"/{self.subpath}" if self.subpath else ""
        return f"github.com/{self.owner}/{self.repo}{tail}"

    @property
    def key(self) -> str:
        """Stable id for "the same target", used to compare a scan with the one before it."""
        return f"github:{self.owner}/{self.repo}/{self.subpath}".lower()


def parse_github_url(url: str) -> GitHubTarget:
    match = _GITHUB_URL.match((url or "").strip())
    if not match:
        raise FetchError(
            "Use a public GitHub link like https://github.com/owner/repo "
            "or https://github.com/owner/repo/tree/main/skills/my-skill"
        )
    subpath = (match["path"] or "").strip("/")
    if ".." in PurePosixPath(subpath).parts:
        raise FetchError("The folder path in the link is not valid.")
    return GitHubTarget(match["owner"], match["repo"], match["ref"] or "", subpath)


def download_github(target: GitHubTarget, dest: Path) -> Path:
    """Download the repo as a zip and unpack it. Returns the folder to scan."""
    ref = target.ref or "HEAD"
    url = f"https://codeload.github.com/{target.owner}/{target.repo}/zip/{ref}"
    buffer = io.BytesIO()
    try:
        with httpx.stream("GET", url, follow_redirects=False, timeout=30) as response:
            if response.status_code == 404:
                raise FetchError("Repository or branch not found. Private repositories are not supported.")
            if response.status_code != 200:
                raise FetchError(f"GitHub answered with status {response.status_code}.")
            for chunk in response.iter_bytes():
                buffer.write(chunk)
                if buffer.tell() > config.MAX_DOWNLOAD_BYTES:
                    raise FetchError(f"Repository is larger than {config.MAX_DOWNLOAD_BYTES // 1048576} MB.")
    except httpx.HTTPError as error:
        raise FetchError(f"Could not reach GitHub: {error.__class__.__name__}") from error

    root = unpack_zip(buffer.getvalue(), dest, strip_top_folder=True)
    if target.subpath:
        root = (root / target.subpath).resolve()
        if not root.is_dir() or dest.resolve() not in root.parents:
            raise FetchError("That folder does not exist in the repository.")
    return root


def unpack_zip(data: bytes, dest: Path, strip_top_folder: bool = False) -> Path:
    """Unpack a zip without trusting anything inside it."""
    dest.mkdir(parents=True, exist_ok=True)
    dest_resolved = dest.resolve()
    try:
        archive = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile as error:
        raise FetchError("That file is not a valid zip archive.") from error

    members = [m for m in archive.infolist() if not m.is_dir()]
    if len(members) > config.MAX_FILES:
        raise FetchError(f"Too many files ({len(members)}). The limit is {config.MAX_FILES}.")
    if sum(m.file_size for m in members) > config.MAX_UNPACKED_BYTES:
        raise FetchError(f"Unpacked size is over {config.MAX_UNPACKED_BYTES // 1048576} MB.")

    written = 0
    for member in members:
        if stat.S_ISLNK(member.external_attr >> 16):
            continue  # symlinks could point outside the folder; skip them
        parts = PurePosixPath(member.filename.replace("\\", "/")).parts
        if strip_top_folder:
            parts = parts[1:]
        if not parts or any(p in ("..", "") or ":" in p for p in parts) or parts[0] == "/":
            continue
        if ".git" in parts:
            continue
        out = dest_resolved.joinpath(*parts)
        if dest_resolved not in out.resolve().parents:
            continue  # zip slip attempt
        out.parent.mkdir(parents=True, exist_ok=True)
        with archive.open(member) as source, open(out, "wb") as sink:
            # Trust the bytes we actually read, not the size the zip header claims.
            while chunk := source.read(1 << 16):
                written += len(chunk)
                if written > config.MAX_UNPACKED_BYTES:
                    raise FetchError("Archive expands beyond the size limit.")
                sink.write(chunk)
    if written == 0:
        raise FetchError("The archive has no readable files.")
    return dest_resolved
