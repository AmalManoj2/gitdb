import os
import hashlib
import datetime
import sqlite3
import db

_UTC = datetime.timezone.utc


# ---------------------------------------------------------------------------
# Custom exception
# ---------------------------------------------------------------------------

class GitDBError(Exception):
    """Raised for all user-facing GitDB errors (bad state, missing files, etc.)"""
    pass


# ---------------------------------------------------------------------------
# P0-T5  — Repository discovery
# ---------------------------------------------------------------------------

def get_repo_path():
    """Walk up from cwd looking for .gitdb/repo.db; raise GitDBError if not found."""
    current = os.getcwd()
    while True:
        candidate = os.path.join(current, ".gitdb", "repo.db")
        if os.path.exists(candidate):
            return candidate
        parent = os.path.dirname(current)
        if parent == current:
            raise GitDBError("fatal: not a gitdb repository")
        current = parent


# ---------------------------------------------------------------------------
# P2-T1  — Initialize a repository
# ---------------------------------------------------------------------------

def init_repo(path):
    """
    Create a new GitDB repository at *path*.

    Steps:
      1. Verify .gitdb/ does not already exist — raise GitDBError if it does.
      2. Create the .gitdb/ directory.
      3. Open (create) repo.db via db.get_connection().
      4. Create all 7 tables via db.create_schema().
      5. Insert the default branch 'main' into refs (with no commit yet).
      6. Set HEAD to point at 'main'.

    Parameters
    ----------
    path : str
        Absolute path to the directory that should become the repo root.
    """
    gitdb_dir = os.path.join(path, ".gitdb")

    # Guard: refuse to re-initialize
    if os.path.exists(gitdb_dir):
        raise GitDBError(
            f"fatal: GitDB repository already exists at {gitdb_dir}"
        )

    # Create the hidden directory that holds repo.db
    os.makedirs(gitdb_dir)

    repo_db_path = os.path.join(gitdb_dir, "repo.db")
    conn = db.get_connection(repo_db_path)

    try:
        # Build all 7 tables
        db.create_schema(conn)

        # Insert the default branch ref (no commit yet → commit_id = None)
        db.insert_ref(conn, "main", None)

        # Point HEAD at 'main'
        db.init_head(conn, "main")

        conn.commit()
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# P2-T2  — SHA-256 hash helpers
# ---------------------------------------------------------------------------

def hash_blob(content: str) -> str:
    """
    Return the 64-character hex SHA-256 of *content* encoded as UTF-8.

    This mirrors how Git identifies blobs: two files with identical content
    get the same hash, so storage is automatically deduplicated.

    Parameters
    ----------
    content : str
        Raw text content of the file.

    Returns
    -------
    str
        64-char lowercase hex digest.
    """
    return hashlib.sha256(content.encode("utf-8")).hexdigest()


def hash_tree(entries: list[tuple[str, str]]) -> str:
    """
    Return the SHA-256 of a tree, given its (filename, blob_id) entries.

    The entries are sorted by filename before hashing so that the same set
    of files always produces the same tree hash regardless of insertion order.

    Each entry is serialised as  'filename:blob_id\\n'  and all lines are
    concatenated before hashing.

    Parameters
    ----------
    entries : list[tuple[str, str]]
        List of (filename, blob_id) pairs — order does not matter.

    Returns
    -------
    str
        64-char lowercase hex digest.
    """
    sorted_entries = sorted(entries, key=lambda e: e[0])   # sort by filename
    serialised = "".join(f"{filename}:{blob_id}\n" for filename, blob_id in sorted_entries)
    return hashlib.sha256(serialised.encode("utf-8")).hexdigest()


def hash_commit(tree_id: str, parent_id, author: str, message: str, timestamp: str) -> str:
    """
    Return the SHA-256 that uniquely identifies a commit object.

    All fields are joined with newlines before hashing.  parent_id may be
    None for root commits; it is converted to the empty string in that case
    so the hash is still deterministic.

    Parameters
    ----------
    tree_id   : str   — SHA-256 of the associated tree.
    parent_id : str | None — SHA-256 of the parent commit, or None.
    author    : str   — Author name / identifier.
    message   : str   — Commit message.
    timestamp : str   — ISO-8601 timestamp string.

    Returns
    -------
    str
        64-char lowercase hex digest.
    """
    parent_str = parent_id if parent_id is not None else ""
    payload = "\n".join([tree_id, parent_str, author, message, timestamp])
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


# ---------------------------------------------------------------------------
# P2-T3  — Stage a file
# ---------------------------------------------------------------------------

def stage_file(repo_db: str, filename: str) -> None:
    """
    Read *filename* from disk, hash its content, store the blob, and add it
    to the staging area so it will be included in the next commit.

    Steps:
      1. Verify the file exists on disk — raise GitDBError if not.
      2. Read the file content as UTF-8 text.
      3. Compute the blob hash via hash_blob().
      4. Call db.insert_blob() (INSERT OR IGNORE — dedup is automatic).
      5. Call db.stage_file() with the blob_id and the current UTC timestamp.

    Parameters
    ----------
    repo_db  : str  — Absolute path to repo.db.
    filename : str  — Path to the file to stage (relative to cwd or absolute).
    """
    # 1. File must exist
    if not os.path.isfile(filename):
        raise GitDBError(f"fatal: path '{filename}' did not match any files")

    # 2. Read content
    with open(filename, "r", encoding="utf-8") as fh:
        content = fh.read()

    # 3. Hash
    blob_id = hash_blob(content)

    # 4 & 5. Persist
    conn = db.get_connection(repo_db)
    try:
        timestamp = datetime.datetime.now(_UTC).isoformat(sep=" ", timespec="seconds")
        db.insert_blob(conn, blob_id, content)
        db.stage_file(conn, filename, blob_id, timestamp)
        conn.commit()
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# P2-T4  — Build a commit
# ---------------------------------------------------------------------------

def create_commit(repo_db: str, message: str, author: str) -> str:
    """
    Snapshot the staging area into a new commit and advance the current branch.

    All steps run inside a single db.transaction() so that a mid-way failure
    leaves the database completely unchanged.

    Steps:
      1. Load staged files — raise GitDBError('nothing to commit') if empty.
      2. Compute the tree hash from the staged (filename, blob_id) pairs.
      3. Insert the tree row and all tree_entry rows.
      4. Resolve HEAD → branch name → current commit_id (parent_id).
      5. Compute the current UTC timestamp.
      6. Compute the commit hash via hash_commit().
      7. Insert the commit row.
      8. Advance the branch ref to the new commit.
      9. Clear the staging area.

    Parameters
    ----------
    repo_db : str  — Absolute path to repo.db.
    message : str  — Commit message supplied by the user.
    author  : str  — Author identifier (usually the OS username).

    Returns
    -------
    str
        The full 64-char commit hash of the newly created commit.
    """
    conn = db.get_connection(repo_db)
    try:
        with db.transaction(conn):
            # 1. Staged files
            staged = db.get_staged_files(conn)          # [(filename, blob_id), ...]
            if not staged:
                raise GitDBError("nothing to commit, working tree clean")

            # 2. Tree hash  (hash_tree sorts internally)
            tree_id = hash_tree(staged)

            # 3. Tree + entries
            db.insert_tree(conn, tree_id)
            for filename, blob_id in staged:
                db.insert_tree_entry(conn, tree_id, blob_id, filename)

            # 4. Parent commit — walk HEAD → branch ref → commit_id
            branch_name = db.get_head(conn)             # e.g. 'main'
            parent_id   = db.get_ref(conn, branch_name) # None for root commit

            # 5. Timestamp
            timestamp = datetime.datetime.now(_UTC).isoformat(sep=" ", timespec="seconds")

            # 6. Commit hash
            commit_id = hash_commit(tree_id, parent_id, author, message, timestamp)

            # 7. Commit row
            db.insert_commit(conn, commit_id, tree_id, parent_id, author, message, timestamp)

            # 8. Advance branch
            db.update_ref(conn, branch_name, commit_id)

            # 9. Clear staging
            db.clear_staging_area(conn)

    finally:
        conn.close()

    return commit_id


# ---------------------------------------------------------------------------
# P2-T5  — Walk commit history (log)
# ---------------------------------------------------------------------------

def get_log(repo_db: str) -> list:
    """
    Return the commit history of the current branch in reverse-chronological
    order (newest commit first).

    The walk starts from the tip commit that the current branch ref points to,
    then follows parent_id links iteratively until parent_id is None (the root
    commit).  An iterative loop is used instead of recursion so that a
    repository with thousands of commits does not hit Python's recursion limit.

    Parameters
    ----------
    repo_db : str
        Absolute path to repo.db.

    Returns
    -------
    list[dict]
        Ordered list of commit dicts, each with keys:
        commit_id, tree_id, parent_id, author, message, timestamp.
        Returns an empty list if the current branch has no commits yet.
    """
    conn = db.get_connection(repo_db)
    try:
        # Step 1 — find the tip commit via HEAD → branch ref
        branch_name = db.get_head(conn)
        tip_commit_id = db.get_ref(conn, branch_name)

        # Step 2 — walk the parent chain iteratively
        history = []
        current_id = tip_commit_id

        while current_id is not None:
            commit = db.get_commit(conn, current_id)
            if commit is None:
                break
            history.append(commit)
            current_id = commit["parent_id"]

    finally:
        conn.close()

    return history


# ---------------------------------------------------------------------------
# P2-T6  — Create a branch
# ---------------------------------------------------------------------------

def create_branch(repo_db: str, branch_name: str) -> None:
    """
    Create a new branch pointing at the same commit as the current branch.

    The new branch starts at whatever commit HEAD currently resolves to.
    If the branch name already exists (IntegrityError from the PRIMARY KEY
    constraint on refs.ref_name), GitDBError is raised instead.

    Parameters
    ----------
    repo_db      : str — Absolute path to repo.db.
    branch_name  : str — Name for the new branch (e.g. 'feature-x').
    """
    import sqlite3 as _sqlite3

    conn = db.get_connection(repo_db)
    try:
        current_branch = db.get_head(conn)
        current_commit_id = db.get_ref(conn, current_branch)

        try:
            db.insert_ref(conn, branch_name, current_commit_id)
            conn.commit()
        except _sqlite3.IntegrityError:
            raise GitDBError(f"fatal: a branch named '{branch_name}' already exists")
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# P2-T7  — List branches
# ---------------------------------------------------------------------------

def list_branches(repo_db: str) -> tuple:
    """
    Return all branch names and the name of the currently active branch.

    Parameters
    ----------
    repo_db : str — Absolute path to repo.db.

    Returns
    -------
    tuple[list[str], str]
        A two-element tuple:
          - First element : list of all branch names (from refs table), sorted.
          - Second element: the current branch name (from HEAD).
    """
    conn = db.get_connection(repo_db)
    try:
        all_refs = db.list_refs(conn)
        branch_names = sorted([row[0] for row in all_refs])
        current_branch = db.get_head(conn)
    finally:
        conn.close()

    return branch_names, current_branch


# ---------------------------------------------------------------------------
# P2-T8  — Switch branch (checkout)
# ---------------------------------------------------------------------------

def checkout_branch(repo_db: str, branch_name: str) -> None:
    """
    Switch the repository's HEAD to point at a different branch.

    Verifies the branch exists before updating HEAD.  GitDBError is raised
    for nonexistent branches rather than silently creating a dangling HEAD.

    Note: GitDB does not implement working-tree file restoration.
    The checkout only updates the HEAD pointer, which determines which branch
    future commits will be added to.

    Parameters
    ----------
    repo_db     : str — Absolute path to repo.db.
    branch_name : str — Name of the branch to switch to.
    """
    conn = db.get_connection(repo_db)
    try:
        target_commit = db.get_ref(conn, branch_name)
        if target_commit is None:
            all_refs = db.list_refs(conn)
            known_branches = [row[0] for row in all_refs]
            if branch_name not in known_branches:
                raise GitDBError(f"error: pathspec '{branch_name}' did not match any branch")

        db.update_head(conn, branch_name)
        conn.commit()
    finally:
        conn.close()
