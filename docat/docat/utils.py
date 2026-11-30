"""
docat utilities
"""

import hashlib
import os
import shutil
from collections import defaultdict
from datetime import datetime
from functools import cache
from pathlib import Path
from zipfile import ZipFile, ZipInfo

from docat.models import Project, ProjectDetail, Projects, ProjectVersion, Stats

NGINX_CONFIG_PATH = Path("/etc/nginx/locations.d")
UPLOAD_FOLDER = "doc"
DB_PATH = "db.json"


def is_dir(self):
    """Return True if this archive member is a directory."""
    if self.filename.endswith("/"):
        return True
    # The ZIP format specification requires to use forward slashes
    # as the directory separator, but in practice some ZIP files
    # created on Windows can use backward slashes.  For compatibility
    # with the extraction code which already handles this:
    if os.path.altsep:
        return self.filename.endswith((os.path.sep, os.path.altsep))
    return False


# Patch is_dir to allow windows zip files to be
# extracted correctly
# see: https://github.com/python/cpython/issues/117084
ZipInfo.is_dir = is_dir  # type: ignore[method-assign]


def create_symlink(source, destination):
    """
    Create a symlink from source to destination, if the
    destination is already a symlink, it will be overwritten.

    Args:
        source (pathlib.Path): path to the source
        destination (pathlib.Path): path to the destination
    """
    if not destination.exists() or (destination.exists() and destination.is_symlink()):
        if destination.is_symlink():
            destination.unlink()  # overwrite existing tag
        destination.symlink_to(source)
        return True
    else:
        return False


def extract_archive(target_file, destination):
    """
    Extracts the given archive to the directory
    and deletes the source afterwards.

    Args:
        target_file (pathlib.Path): target archive
        destination: (pathlib.Path): destination of the extracted archive
    """
    if target_file.suffix == ".zip":
        # this is required to extract zip files created
        # on windows machines (https://stackoverflow.com/a/52091659/12356463)
        os.path.altsep = "\\"
        with ZipFile(target_file, "r") as zipf:
            zipf.extractall(path=destination)
        target_file.unlink()  # remove the zip file


def remove_docs(project: str, version: str, upload_folder_path: Path, overwrite: bool = False):
    """
    Delete documentation

    Args:
        project (str): name of the project
        version (str): project version
        overwrite (bool): the version is about to be uploaded again, so keep its
            tags and the project (with its logo) even if no other version is left
    """
    docs = upload_folder_path / project / version
    if docs.exists():
        # remove the requested version
        # rmtree can not remove a symlink
        if docs.is_symlink():
            docs.unlink()
        else:
            shutil.rmtree(docs)

        # remove size info
        (upload_folder_path / project / ".size").unlink(missing_ok=True)

        if overwrite:
            return

        # remove dead symlinks
        for link in (s for s in docs.parent.iterdir() if s.is_symlink()):
            if not link.resolve().exists():
                link.unlink()

        # remove empty projects
        if not [d for d in docs.parent.iterdir() if d.is_dir()]:
            shutil.rmtree(docs.parent)
            nginx_config = NGINX_CONFIG_PATH / f"{project}-doc.conf"
            if nginx_config.exists():
                nginx_config.unlink()
    else:
        return f"Could not find version '{docs}'"


def calculate_token(password, salt):
    """
    Wrapper function for pbkdf2_hmac to ensure consistent use of
    hash digest algorithm and iteration count.

    Args:
        password (str): the password to hash
        salt (byte): the salt used for the password
    """
    return hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, 100000).hex()


def is_forbidden_project_name(name: str) -> bool:
    """
    Checks if the given project name is forbidden.
    The project name is forbidden if it conflicts with
    a page on the docat website.
    """
    name = name.lower().strip()
    return name in ["upload", "claim", "delete", "help", "doc", "api"]


UNITS_MAPPING = [
    (1 << 50, " PB"),
    (1 << 40, " TB"),
    (1 << 30, " GB"),
    (1 << 20, " MB"),
    (1 << 10, " KB"),
    (1, " byte"),
]


def readable_size(bytes: int) -> str:
    """
    Get human-readable file sizes.
    simplified version of https://pypi.python.org/pypi/hurry.filesize/

    https://stackoverflow.com/a/12912296/12356463
    """
    size_suffix = ""
    for factor, suffix in UNITS_MAPPING:
        if bytes >= factor:
            size_suffix = suffix
            break

    amount = int(bytes / factor)
    if size_suffix == " byte" and amount > 1:
        size_suffix = size_suffix + "s"

    if amount == 0:
        size_suffix = " bytes"

    return str(amount) + size_suffix


@cache
def get_dir_size(path: Path) -> int:
    """
    Calculate the total size of a directory.

    Results are cached (memoizing) by path.
    """
    total = 0
    with os.scandir(path) as it:
        for entry in it:
            if entry.is_symlink():
                # skip symlinks
                pass
            elif entry.is_file():
                total += entry.stat().st_size
            elif entry.is_dir():
                total += get_dir_size(entry.path)
    return total


@cache
def get_system_stats(upload_folder_path: Path) -> Stats:
    """
    Return all docat statistics.

    Results are cached (memoizing) by path.
    """
    dirs = 0
    versions = 0
    size = 0
    # Note: Not great nesting with the deep nesting
    # but it needs to run fast, consider speed when refactoring!
    with os.scandir(upload_folder_path) as root:
        for f in root:
            if f.is_dir():
                dirs += 1
                with os.scandir(f.path) as project:
                    for v in project:
                        # check symlink first: DirEntry.is_dir() raises on symlink loops
                        if not v.is_symlink() and v.is_dir():
                            size += get_dir_size(v.path)
                            versions += 1

    return Stats(
        n_projects=dirs,
        n_versions=versions,
        storage=readable_size(size),
    )


def get_all_projects(upload_folder_path: Path, include_hidden: bool) -> Projects:
    """
    Returns all projects in the upload folder.
    """
    projects: list[Project] = []

    with os.scandir(upload_folder_path) as it:
        project_entries = sorted((e for e in it if e.is_dir()), key=lambda e: e.name)

    for entry in project_entries:
        details = get_project_details(upload_folder_path, entry.name, include_hidden)

        if details is None:
            continue

        if len(details.versions) < 1:
            continue

        project_has_logo = os.path.exists(os.path.join(entry.path, "logo"))
        projects.append(
            Project(
                name=entry.name,
                logo=project_has_logo,
                versions=details.versions,
            )
        )

    return Projects(projects=projects)


def get_version_timestamp(version_folder_entry: os.DirEntry[str]) -> datetime:
    """
    Returns the timestamp of a version
    """
    return datetime.fromtimestamp(version_folder_entry.stat().st_ctime)


def get_project_details(upload_folder_path: Path, project_name: str, include_hidden: bool) -> ProjectDetail | None:
    """
    Returns all versions and tags for a project.
    """
    docs_folder = upload_folder_path / project_name

    if not docs_folder.exists():
        return None

    versions: list[ProjectVersion] = []
    tag_map: dict[str, list[str]] = defaultdict(list)
    docs_real = os.path.realpath(docs_folder)

    with os.scandir(docs_folder) as it:
        entries = list(it)

    for entry in entries:
        if entry.is_symlink() and entry.is_dir():
            target = os.path.realpath(entry.path)
            if os.path.dirname(target) == docs_real:
                tag_map[os.path.basename(os.readlink(entry.path))].append(entry.name)

    for entry in entries:
        if entry.is_symlink() or not entry.is_dir():
            continue

        hidden = os.path.exists(os.path.join(entry.path, ".hidden"))
        if hidden and not include_hidden:
            continue

        versions.append(
            ProjectVersion(
                name=entry.name,
                tags=tag_map.get(entry.name, []),
                timestamp=get_version_timestamp(entry),
                hidden=hidden,
            )
        )

    versions.sort(key=lambda v: v.name, reverse=True)
    return ProjectDetail(name=project_name, versions=versions)
