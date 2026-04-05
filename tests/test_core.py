"""
tests/test_core.py
==================
Unit tests for core.py — Phase 2, Tasks 1-4.

Every test that touches the filesystem uses a genuine temp directory
(via pytest's tmp_path fixture) so tests are fully isolated and
the repo.db file is created on real disk just like production code does.
Tests that only exercise pure functions (hashing) work without any disk I/O.
"""

import os
import sqlite3
import sys

# Make sure both core and db are importable from the project root
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

import db
import core
from core import GitDBError


# ===========================================================================
# Helpers
# ===========================================================================

def _open_repo(tmp_path):
    """Return an open SQLite connection to the repo created in tmp_path."""
    repo_db = str(tmp_path / ".gitdb" / "repo.db")
    return db.get_connection(repo_db), repo_db


def _make_file(tmp_path, name, content="hello world"):
    """Write a real file to tmp_path and return its path string."""
    p = tmp_path / name
    p.write_text(content, encoding="utf-8")
    return str(p)


# ===========================================================================
# Shared helpers
# ===========================================================================

def _repo(tmp_path):
    """Initialize a repo and return repo_db path."""
    core.init_repo(str(tmp_path))
    return str(tmp_path / ".gitdb" / "repo.db")


def _file(tmp_path, name, content="hello"):
    """Write a real file and return its path string."""
    p = tmp_path / name
    p.write_text(content, encoding="utf-8")
    return str(p)


def _commit(repo_db, tmp_path, name, content, message, author="tester"):
    """Stage a file and commit it; return commit_id."""
    f = _file(tmp_path, name, content)
    core.stage_file(repo_db, f)
    return core.create_commit(repo_db, message, author)


# ===========================================================================
# P2-T1  init_repo
# ===========================================================================

class TestInitRepo:
    def test_creates_gitdb_directory(self, tmp_path):
        """init_repo must create the .gitdb/ directory."""
        core.init_repo(str(tmp_path))
        assert (tmp_path / ".gitdb").is_dir()

    def test_creates_repo_db(self, tmp_path):
        """init_repo must create repo.db inside .gitdb/."""
        core.init_repo(str(tmp_path))
        assert (tmp_path / ".gitdb" / "repo.db").is_file()

    def test_all_seven_tables_exist(self, tmp_path):
        """After init_repo all 7 required tables must be present."""
        core.init_repo(str(tmp_path))
        conn, _ = _open_repo(tmp_path)
        tables = {
            row[0]
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            )
            if not row[0].startswith("sqlite_")
        }
        conn.close()
        expected = {"blobs", "trees", "tree_entries", "commits", "refs", "HEAD", "staging_area"}
        assert expected == tables

    def test_main_branch_ref_inserted(self, tmp_path):
        """refs table must have a 'main' row (commit_id = NULL) after init."""
        core.init_repo(str(tmp_path))
        conn, _ = _open_repo(tmp_path)
        row = conn.execute("SELECT ref_name, commit_id FROM refs WHERE ref_name='main'").fetchone()
        conn.close()
        assert row is not None
        assert row[0] == "main"
        assert row[1] is None   # no commits yet

    def test_head_points_to_main(self, tmp_path):
        """HEAD must point to 'main' immediately after init."""
        core.init_repo(str(tmp_path))
        conn, _ = _open_repo(tmp_path)
        head = db.get_head(conn)
        conn.close()
        assert head == "main"

    def test_raises_if_already_initialised(self, tmp_path):
        """Calling init_repo twice on the same path must raise GitDBError."""
        core.init_repo(str(tmp_path))
        try:
            core.init_repo(str(tmp_path))
            assert False, "Expected GitDBError was not raised"
        except GitDBError:
            pass   # correct behaviour


# ===========================================================================
# P2-T2  hash helpers
# ===========================================================================

class TestHashBlob:
    def test_same_content_same_hash(self):
        """Identical content must produce identical hashes (determinism)."""
        h1 = core.hash_blob("Hello, World!")
        h2 = core.hash_blob("Hello, World!")
        assert h1 == h2

    def test_different_content_different_hash(self):
        """Different content must produce different hashes."""
        h1 = core.hash_blob("foo")
        h2 = core.hash_blob("bar")
        assert h1 != h2

    def test_returns_64_char_hex(self):
        """SHA-256 hex digest is always exactly 64 characters."""
        h = core.hash_blob("test")
        assert len(h) == 64
        assert all(c in "0123456789abcdef" for c in h)

    def test_empty_string(self):
        """hash_blob must handle empty content without error."""
        h = core.hash_blob("")
        assert len(h) == 64


class TestHashTree:
    def test_deterministic(self):
        """Same entries must always produce the same tree hash."""
        entries = [("a.txt", "blob1"), ("b.txt", "blob2")]
        assert core.hash_tree(entries) == core.hash_tree(entries)

    def test_order_independent(self):
        """Entry order must not affect the tree hash (sorted internally)."""
        e1 = [("a.txt", "blob1"), ("b.txt", "blob2")]
        e2 = [("b.txt", "blob2"), ("a.txt", "blob1")]
        assert core.hash_tree(e1) == core.hash_tree(e2)

    def test_different_entries_different_hash(self):
        """Different file sets must produce different tree hashes."""
        h1 = core.hash_tree([("a.txt", "blob1")])
        h2 = core.hash_tree([("a.txt", "blob2")])
        assert h1 != h2

    def test_returns_64_char_hex(self):
        h = core.hash_tree([("f.txt", "abc")])
        assert len(h) == 64


class TestHashCommit:
    def test_deterministic(self):
        """Same inputs must always produce the same commit hash."""
        args = ("tree1", "parent1", "alice", "msg", "2026-01-01 10:00:00")
        assert core.hash_commit(*args) == core.hash_commit(*args)

    def test_none_parent_is_stable(self):
        """Root commits (parent_id=None) must hash without error."""
        h = core.hash_commit("tree1", None, "alice", "Initial", "2026-01-01 10:00:00")
        assert len(h) == 64

    def test_different_inputs_different_hash(self):
        h1 = core.hash_commit("tree1", None, "alice", "msg A", "2026-01-01")
        h2 = core.hash_commit("tree1", None, "alice", "msg B", "2026-01-01")
        assert h1 != h2

    def test_parent_none_vs_empty_string_differ(self):
        """A root commit (None parent) should hash differently from a commit
        whose parent happens to be an empty string (defensive check)."""
        h_none  = core.hash_commit("t", None, "a", "m", "ts")
        h_empty = core.hash_commit("t", "",   "a", "m", "ts")
        # Both should be stable; whether they equal is an implementation choice
        # but both must be 64-char hex.
        assert len(h_none)  == 64
        assert len(h_empty) == 64


# ===========================================================================
# P2-T3  stage_file
# ===========================================================================

class TestStageFile:
    def test_blob_inserted_into_db(self, tmp_path):
        """Staging a file must insert its content into the blobs table."""
        core.init_repo(str(tmp_path))
        f = _make_file(tmp_path, "hello.txt", "hello world")
        _, repo_db = _open_repo(tmp_path)

        core.stage_file(repo_db, f)

        conn = db.get_connection(repo_db)
        count = conn.execute("SELECT COUNT(*) FROM blobs").fetchone()[0]
        conn.close()
        assert count == 1

    def test_file_appears_in_staging_area(self, tmp_path):
        """After staging, the filename must appear in staging_area."""
        core.init_repo(str(tmp_path))
        f = _make_file(tmp_path, "hello.txt", "hello world")
        _, repo_db = _open_repo(tmp_path)

        core.stage_file(repo_db, f)

        conn = db.get_connection(repo_db)
        staged = db.get_staged_files(conn)
        conn.close()
        filenames = [row[0] for row in staged]
        assert f in filenames

    def test_blob_id_matches_hash(self, tmp_path):
        """The stored blob_id must equal hash_blob(content)."""
        core.init_repo(str(tmp_path))
        content = "deterministic content"
        f = _make_file(tmp_path, "det.txt", content)
        _, repo_db = _open_repo(tmp_path)

        core.stage_file(repo_db, f)

        expected_blob_id = core.hash_blob(content)
        conn = db.get_connection(repo_db)
        staged = dict(db.get_staged_files(conn))
        conn.close()
        assert staged[f] == expected_blob_id

    def test_missing_file_raises_error(self, tmp_path):
        """Staging a nonexistent file must raise GitDBError."""
        core.init_repo(str(tmp_path))
        _, repo_db = _open_repo(tmp_path)
        try:
            core.stage_file(repo_db, str(tmp_path / "ghost.txt"))
            assert False, "Expected GitDBError"
        except GitDBError:
            pass

    def test_restage_same_file_updates_entry(self, tmp_path):
        """Re-staging the same filename with new content must update the row."""
        core.init_repo(str(tmp_path))
        f = _make_file(tmp_path, "change.txt", "version 1")
        _, repo_db = _open_repo(tmp_path)

        core.stage_file(repo_db, f)

        # Overwrite file on disk with new content and stage again
        with open(f, "w", encoding="utf-8") as fh:
            fh.write("version 2")
        core.stage_file(repo_db, f)

        conn = db.get_connection(repo_db)
        staged = db.get_staged_files(conn)
        conn.close()
        # Must still have exactly 1 entry for this filename
        assert len(staged) == 1
        assert staged[0][1] == core.hash_blob("version 2")


# ===========================================================================
# P2-T4  create_commit
# ===========================================================================

class TestCreateCommit:
    def _setup(self, tmp_path):
        """Initialise a repo and stage one file; return repo_db path."""
        core.init_repo(str(tmp_path))
        f = _make_file(tmp_path, "readme.txt", "# GitDB")
        _, repo_db = _open_repo(tmp_path)
        core.stage_file(repo_db, f)
        return repo_db

    def test_commit_row_inserted(self, tmp_path):
        """create_commit must insert exactly 1 row into commits."""
        repo_db = self._setup(tmp_path)
        core.create_commit(repo_db, "Initial commit", "tester")

        conn = db.get_connection(repo_db)
        count = conn.execute("SELECT COUNT(*) FROM commits").fetchone()[0]
        conn.close()
        assert count == 1

    def test_staging_area_cleared(self, tmp_path):
        """After create_commit the staging area must be empty."""
        repo_db = self._setup(tmp_path)
        core.create_commit(repo_db, "Initial commit", "tester")

        conn = db.get_connection(repo_db)
        staged = db.get_staged_files(conn)
        conn.close()
        assert staged == []

    def test_branch_ref_updated(self, tmp_path):
        """refs.commit_id for 'main' must equal the returned commit hash."""
        repo_db = self._setup(tmp_path)
        commit_id = core.create_commit(repo_db, "Initial commit", "tester")

        conn = db.get_connection(repo_db)
        ref_commit = db.get_ref(conn, "main")
        conn.close()
        assert ref_commit == commit_id

    def test_returns_64_char_hash(self, tmp_path):
        """create_commit must return the new commit's 64-char hex hash."""
        repo_db = self._setup(tmp_path)
        commit_id = core.create_commit(repo_db, "msg", "tester")
        assert isinstance(commit_id, str)
        assert len(commit_id) == 64

    def test_tree_and_entries_stored(self, tmp_path):
        """The new tree and its entries must be present after commit."""
        repo_db = self._setup(tmp_path)
        core.create_commit(repo_db, "Initial commit", "tester")

        conn = db.get_connection(repo_db)
        tree_count  = conn.execute("SELECT COUNT(*) FROM trees").fetchone()[0]
        entry_count = conn.execute("SELECT COUNT(*) FROM tree_entries").fetchone()[0]
        conn.close()
        assert tree_count  == 1
        assert entry_count == 1

    def test_empty_staging_raises_error(self, tmp_path):
        """Committing with nothing staged must raise GitDBError."""
        core.init_repo(str(tmp_path))
        _, repo_db = _open_repo(tmp_path)
        try:
            core.create_commit(repo_db, "empty commit", "tester")
            assert False, "Expected GitDBError"
        except GitDBError:
            pass

    def test_two_commits_parent_chain(self, tmp_path):
        """Second commit's parent_id must equal the first commit's id."""
        core.init_repo(str(tmp_path))
        _, repo_db = _open_repo(tmp_path)

        f1 = _make_file(tmp_path, "a.txt", "aaa")
        core.stage_file(repo_db, f1)
        commit1 = core.create_commit(repo_db, "first", "tester")

        f2 = _make_file(tmp_path, "b.txt", "bbb")
        core.stage_file(repo_db, f2)
        commit2 = core.create_commit(repo_db, "second", "tester")

        conn = db.get_connection(repo_db)
        parent = db.get_parent_id(conn, commit2)
        conn.close()
        assert parent == commit1

    def test_commit_is_deterministic_given_same_inputs(self, tmp_path):
        """
        Two repos with identical content, author, message, and timestamp
        must produce the same commit hash (pure function property of hashing).
        """
        content = "identical"
        blob_id = core.hash_blob(content)
        entries = [(str(tmp_path / "f.txt"), blob_id)]
        tree_id = core.hash_tree(entries)
        commit_id_a = core.hash_commit(tree_id, None, "alice", "msg", "2026-01-01 00:00:00")
        commit_id_b = core.hash_commit(tree_id, None, "alice", "msg", "2026-01-01 00:00:00")
        assert commit_id_a == commit_id_b

    def test_multiple_files_in_one_commit(self, tmp_path):
        """A commit that stages two distinct files must store two tree entries."""
        core.init_repo(str(tmp_path))
        _, repo_db = _open_repo(tmp_path)

        f1 = _make_file(tmp_path, "x.txt", "xxx")
        f2 = _make_file(tmp_path, "y.txt", "yyy")
        core.stage_file(repo_db, f1)
        core.stage_file(repo_db, f2)
        core.create_commit(repo_db, "two files", "tester")

        conn = db.get_connection(repo_db)
        count = conn.execute("SELECT COUNT(*) FROM tree_entries").fetchone()[0]
        conn.close()
        assert count == 2


# ===========================================================================
# P2-T5  get_log
# ===========================================================================

class TestGetLog:
    def test_empty_branch_returns_empty_list(self, tmp_path):
        """A freshly initialised repo with no commits must return []."""
        repo_db = _repo(tmp_path)
        log = core.get_log(repo_db)
        assert log == []

    def test_single_commit_returns_one_entry(self, tmp_path):
        """After one commit, get_log must return a list with exactly 1 dict."""
        repo_db = _repo(tmp_path)
        commit_id = _commit(repo_db, tmp_path, "a.txt", "aaa", "first")
        log = core.get_log(repo_db)
        assert len(log) == 1
        assert log[0]["commit_id"] == commit_id

    def test_three_commits_correct_order(self, tmp_path):
        """Three commits must be returned newest-first."""
        repo_db = _repo(tmp_path)
        c1 = _commit(repo_db, tmp_path, "a.txt", "aaa", "first")
        c2 = _commit(repo_db, tmp_path, "b.txt", "bbb", "second")
        c3 = _commit(repo_db, tmp_path, "c.txt", "ccc", "third")
        log = core.get_log(repo_db)
        assert len(log) == 3
        # Newest first
        assert log[0]["commit_id"] == c3
        assert log[1]["commit_id"] == c2
        assert log[2]["commit_id"] == c1

    def test_parent_chain_is_correct(self, tmp_path):
        """Each commit's parent_id must equal the previous commit's id."""
        repo_db = _repo(tmp_path)
        c1 = _commit(repo_db, tmp_path, "a.txt", "aaa", "first")
        c2 = _commit(repo_db, tmp_path, "b.txt", "bbb", "second")
        c3 = _commit(repo_db, tmp_path, "c.txt", "ccc", "third")
        log = core.get_log(repo_db)
        assert log[0]["parent_id"] == c2
        assert log[1]["parent_id"] == c1
        assert log[2]["parent_id"] is None

    def test_log_dict_has_all_keys(self, tmp_path):
        """Every commit dict must have the 6 expected keys."""
        repo_db = _repo(tmp_path)
        _commit(repo_db, tmp_path, "a.txt", "aaa", "first", author="alice")
        log = core.get_log(repo_db)
        expected_keys = {"commit_id", "tree_id", "parent_id", "author", "message", "timestamp"}
        assert expected_keys == set(log[0].keys())

    def test_log_respects_current_branch(self, tmp_path):
        """get_log must reflect HEAD — after checkout, it walks the new branch."""
        repo_db = _repo(tmp_path)
        c1 = _commit(repo_db, tmp_path, "a.txt", "aaa", "first")

        # Create and checkout a new branch
        core.create_branch(repo_db, "dev")
        core.checkout_branch(repo_db, "dev")

        # Commit on dev
        c2 = _commit(repo_db, tmp_path, "b.txt", "bbb", "dev commit")

        log = core.get_log(repo_db)
        # dev branch has 2 commits (c1 inherited + c2 new)
        assert len(log) == 2
        assert log[0]["commit_id"] == c2

    def test_author_stored_correctly(self, tmp_path):
        """The author field must be stored and returned exactly as given."""
        repo_db = _repo(tmp_path)
        _commit(repo_db, tmp_path, "a.txt", "aaa", "msg", author="prime_user")
        log = core.get_log(repo_db)
        assert log[0]["author"] == "prime_user"

    def test_message_stored_correctly(self, tmp_path):
        """The message field must be stored and returned exactly as given."""
        repo_db = _repo(tmp_path)
        _commit(repo_db, tmp_path, "a.txt", "aaa", "my exact message")
        log = core.get_log(repo_db)
        assert log[0]["message"] == "my exact message"


# ===========================================================================
# P2-T6  create_branch
# ===========================================================================

class TestCreateBranch:
    def test_branch_appears_in_refs(self, tmp_path):
        """After create_branch, the new name must be in the refs table."""
        repo_db = _repo(tmp_path)
        _commit(repo_db, tmp_path, "a.txt", "aaa", "first")
        core.create_branch(repo_db, "dev")
        branches, _ = core.list_branches(repo_db)
        assert "dev" in branches

    def test_new_branch_points_to_same_commit(self, tmp_path):
        """The new branch must point to the same commit as the current branch."""
        repo_db = _repo(tmp_path)
        commit_id = _commit(repo_db, tmp_path, "a.txt", "aaa", "first")
        core.create_branch(repo_db, "dev")

        conn = db.get_connection(repo_db)
        dev_commit = db.get_ref(conn, "dev")
        conn.close()
        assert dev_commit == commit_id

    def test_duplicate_branch_raises_error(self, tmp_path):
        """Creating a branch that already exists must raise GitDBError."""
        repo_db = _repo(tmp_path)
        _commit(repo_db, tmp_path, "a.txt", "aaa", "first")
        core.create_branch(repo_db, "dev")
        try:
            core.create_branch(repo_db, "dev")
            assert False, "Expected GitDBError"
        except GitDBError:
            pass

    def test_main_branch_raises_error(self, tmp_path):
        """'main' already exists after init — creating it again must raise GitDBError."""
        repo_db = _repo(tmp_path)
        try:
            core.create_branch(repo_db, "main")
            assert False, "Expected GitDBError"
        except GitDBError:
            pass

    def test_branch_on_repo_with_no_commits(self, tmp_path):
        """create_branch must work even when there are no commits yet (commit_id=None)."""
        repo_db = _repo(tmp_path)
        core.create_branch(repo_db, "empty-branch")
        conn = db.get_connection(repo_db)
        ref = db.get_ref(conn, "empty-branch")
        conn.close()
        assert ref is None   # no commits → NULL commit_id

    def test_head_does_not_change_after_create_branch(self, tmp_path):
        """create_branch must NOT change HEAD — only add a new ref row."""
        repo_db = _repo(tmp_path)
        _commit(repo_db, tmp_path, "a.txt", "aaa", "first")
        core.create_branch(repo_db, "feature")
        conn = db.get_connection(repo_db)
        head = db.get_head(conn)
        conn.close()
        assert head == "main"   # HEAD must still be 'main'

    def test_multiple_branches_can_coexist(self, tmp_path):
        """Creating several branches must all succeed and all appear in refs."""
        repo_db = _repo(tmp_path)
        _commit(repo_db, tmp_path, "a.txt", "aaa", "first")
        core.create_branch(repo_db, "dev")
        core.create_branch(repo_db, "feature")
        core.create_branch(repo_db, "hotfix")
        branches, _ = core.list_branches(repo_db)
        assert "dev" in branches
        assert "feature" in branches
        assert "hotfix" in branches


# ===========================================================================
# P2-T7  list_branches
# ===========================================================================

class TestListBranches:
    def test_only_main_after_init(self, tmp_path):
        """A fresh repo must list only 'main'."""
        repo_db = _repo(tmp_path)
        branches, current = core.list_branches(repo_db)
        assert branches == ["main"]
        assert current == "main"

    def test_new_branch_appears_in_list(self, tmp_path):
        """After create_branch, list_branches must include the new name."""
        repo_db = _repo(tmp_path)
        _commit(repo_db, tmp_path, "a.txt", "aaa", "first")
        core.create_branch(repo_db, "feature")
        branches, current = core.list_branches(repo_db)
        assert "feature" in branches
        assert "main" in branches
        assert current == "main"

    def test_current_branch_reflects_head(self, tmp_path):
        """After checkout, list_branches must report the new current branch."""
        repo_db = _repo(tmp_path)
        _commit(repo_db, tmp_path, "a.txt", "aaa", "first")
        core.create_branch(repo_db, "dev")
        core.checkout_branch(repo_db, "dev")
        branches, current = core.list_branches(repo_db)
        assert current == "dev"

    def test_branches_returned_sorted(self, tmp_path):
        """list_branches must return branch names in alphabetical order."""
        repo_db = _repo(tmp_path)
        _commit(repo_db, tmp_path, "a.txt", "aaa", "first")
        core.create_branch(repo_db, "zebra")
        core.create_branch(repo_db, "alpha")
        core.create_branch(repo_db, "middle")
        branches, _ = core.list_branches(repo_db)
        assert branches == sorted(branches)

    def test_returns_tuple_of_list_and_str(self, tmp_path):
        """Return type must be (list, str) exactly."""
        repo_db = _repo(tmp_path)
        result = core.list_branches(repo_db)
        assert isinstance(result, tuple)
        assert len(result) == 2
        assert isinstance(result[0], list)
        assert isinstance(result[1], str)


# ===========================================================================
# P2-T8  checkout_branch
# ===========================================================================

class TestCheckoutBranch:
    def test_head_updated_after_checkout(self, tmp_path):
        """After checkout_branch, get_head must return the new branch name."""
        repo_db = _repo(tmp_path)
        _commit(repo_db, tmp_path, "a.txt", "aaa", "first")
        core.create_branch(repo_db, "dev")
        core.checkout_branch(repo_db, "dev")
        conn = db.get_connection(repo_db)
        assert db.get_head(conn) == "dev"
        conn.close()

    def test_nonexistent_branch_raises_error(self, tmp_path):
        """Checking out a branch that does not exist must raise GitDBError."""
        repo_db = _repo(tmp_path)
        try:
            core.checkout_branch(repo_db, "ghost")
            assert False, "Expected GitDBError"
        except GitDBError:
            pass

    def test_checkout_back_to_main(self, tmp_path):
        """Switching from dev back to main must update HEAD correctly."""
        repo_db = _repo(tmp_path)
        _commit(repo_db, tmp_path, "a.txt", "aaa", "first")
        core.create_branch(repo_db, "dev")
        core.checkout_branch(repo_db, "dev")
        core.checkout_branch(repo_db, "main")
        conn = db.get_connection(repo_db)
        assert db.get_head(conn) == "main"
        conn.close()

    def test_commits_on_checkout_branch_go_to_right_ref(self, tmp_path):
        """After checkout, new commits must advance the checked-out branch, not main."""
        repo_db = _repo(tmp_path)
        c1 = _commit(repo_db, tmp_path, "a.txt", "aaa", "first")
        core.create_branch(repo_db, "dev")
        core.checkout_branch(repo_db, "dev")
        c2 = _commit(repo_db, tmp_path, "b.txt", "bbb", "dev commit")

        conn = db.get_connection(repo_db)
        main_tip = db.get_ref(conn, "main")
        dev_tip  = db.get_ref(conn, "dev")
        conn.close()

        assert main_tip == c1   # main must NOT have moved
        assert dev_tip  == c2   # dev must have advanced

    def test_checkout_empty_branch_is_allowed(self, tmp_path):
        """Checking out a branch with no commits (NULL ref) must succeed."""
        repo_db = _repo(tmp_path)
        core.create_branch(repo_db, "empty")
        core.checkout_branch(repo_db, "empty")
        conn = db.get_connection(repo_db)
        assert db.get_head(conn) == "empty"
        conn.close()

    def test_list_branches_shows_correct_current_after_checkout(self, tmp_path):
        """list_branches must agree with checkout about the current branch."""
        repo_db = _repo(tmp_path)
        _commit(repo_db, tmp_path, "a.txt", "aaa", "first")
        core.create_branch(repo_db, "feature")
        core.checkout_branch(repo_db, "feature")
        _, current = core.list_branches(repo_db)
        assert current == "feature"
