"""Owner-only backup artifacts: POSIX 0o600 and explicit Windows ACLs."""
import os
import re
import subprocess
from pathlib import Path

_FORBIDDEN_PRINCIPAL = re.compile(
    r"(?:^|\\)(Everyone|Users|Authenticated Users)(?:\b|:)",
    re.IGNORECASE,
)
_ACE = re.compile(r"([\w\s.-]+(?:\\[\w\s.-]+)+):((?:\([^)]+\))+)")


def open_private(path, flags=None):
    """Create a new file readable and writable only by the current user."""
    flags = flags if flags is not None else (os.O_WRONLY | os.O_CREAT | os.O_EXCL)
    descriptor = os.open(path, flags, 0o600)
    restrict_private_path(path)
    return descriptor


def restrict_private_path(path):
    """Apply owner-only permissions after create, rename, or download."""
    path = Path(path)
    if os.name == "nt":
        _restrict_windows(path)
    else:
        os.chmod(path, 0o600)


def assert_owner_only_private_file(path):
    """Test helper: POSIX mode 0o600 or Windows ACL with no broad principals."""
    path = Path(path)
    if not path.is_file():
        raise AssertionError(f"Expected a private file at {path}")
    if os.name != "nt":
        mode = path.stat().st_mode & 0o777
        if mode != 0o600:
            raise AssertionError(f"Expected mode 0o600, got {oct(mode)}")
        return
    _assert_windows_private(path)


def _restrict_windows(path):
    user = os.environ.get("USERNAME") or os.environ.get("USER")
    if not user:
        raise RuntimeError("Cannot restrict a private backup file without a local user name")
    result = subprocess.run(
        ["icacls", str(path), "/inheritance:r", "/grant:r", f"{user}:(F)"],
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    if result.returncode:
        detail = (result.stderr or result.stdout or "").strip()
        raise RuntimeError("Could not restrict private backup file access" + (f": {detail}" if detail else ""))


def _parse_icacls_aces(stdout):
    aces = []
    for line in stdout.splitlines():
        line = line.strip()
        if not line or line.startswith("Successfully"):
            continue
        if len(line) > 2 and line[1] == ":" and " " in line:
            line = line.split(" ", 1)[1]
        for match in _ACE.finditer(line):
            aces.append((match.group(1).strip(), match.group(2)))
    return aces


def _assert_windows_private(path):
    result = subprocess.run(
        ["icacls", str(path)],
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    if result.returncode:
        raise AssertionError(f"icacls query failed: {(result.stderr or result.stdout).strip()}")
    aces = _parse_icacls_aces(result.stdout)
    user = (os.environ.get("USERNAME") or os.environ.get("USER") or "").casefold()
    if not user:
        raise AssertionError("Cannot verify private backup ACL without a local user name")
    if not aces:
        raise AssertionError("No ACEs found on private backup file")
    for principal, perms in aces:
        if "(I)" in perms:
            raise AssertionError(f"Inherited ACE not allowed: {principal}{perms}")
        if _FORBIDDEN_PRINCIPAL.search(principal):
            raise AssertionError(f"Forbidden principal on private file: {principal}")
    owner_matches = [
        principal for principal, _ in aces
        if principal.casefold() == user or principal.casefold().endswith("\\" + user)
    ]
    if len(aces) != 1 or not owner_matches:
        raise AssertionError(
            f"Expected exactly one owner ACE for {user!r}, got {[(p, m) for p, m in aces]!r}"
        )