from itertools import count
import sqlite3
import sys
import os
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))
import db

def test_create_schema():
    conn = sqlite3.connect(":memory:")
    db.create_schema(conn)
    tables = conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
    table_names = {t[0] for t in tables if not t[0].startswith('sqlite_')}
    expected = {"blobs", "trees", "tree_entries", "commits", "refs", "HEAD", "staging_area"}
    assert expected == table_names

def test_insert_blob():
    conn=sqlite3.connect(":memory:")
    db.create_schema(conn)
    db.insert_blob(conn, "abc123", "Hello World!")
    
    content=db.get_blob(conn, "abc123")
    assert content == "Hello World!"
def test_insert_blob_duplicate():
    conn=sqlite3.connect(":memory:")
    db.create_schema(conn)
    db.insert_blob(conn, "abc123", "Hello World!")
    db.insert_blob(conn, "abc123", "New Content")
    
    content=db.get_blob(conn, "abc123")
    assert content == "Hello World!"
    count = conn.execute("SELECT COUNT(*) FROM blobs").fetchone()[0]
    assert count == 1

def test_insert_tree_entries():
    conn = sqlite3.connect(":memory:")
    db.create_schema(conn)
    # first insert blobs (needed for FK)
    db.insert_blob(conn, "blob1", "content1")
    db.insert_blob(conn, "blob2", "content2")
    db.insert_blob(conn, "blob3", "content3")
    # insert a tree
    db.insert_tree(conn, "tree1")
    # insert 3 entries in non-alphabetical order
    db.insert_tree_entry(conn, "tree1", "blob2", "banana.txt")
    db.insert_tree_entry(conn, "tree1", "blob1", "apple.txt")
    db.insert_tree_entry(conn, "tree1", "blob3", "cherry.txt")
    # get entries back
    entries = db.get_tree_entries(conn, "tree1")
    # assert sorted by filename
    assert entries == [
        ("apple.txt", "blob1"),
        ("banana.txt", "blob2"),
        ("cherry.txt", "blob3"),
    ]
def test_insert_commit():
    conn = sqlite3.connect(":memory:")
    db.create_schema(conn)
    db.insert_tree(conn, "tree1")
    
    # Insert root commit and child commit
    db.insert_commit(conn, "commit1", "tree1", None, "prime_commit", "Initial commit", "2026-01-01 10:00:00")
    db.insert_commit(conn, "commit2", "tree1", "commit1", "prime_commit", "Second commit", "2026-01-01 11:00:00")
    
    # Traverse the chain backward
    parent = db.get_parent_id(conn, "commit2")
    assert parent == "commit1"

def test_refs_insert_and_update():
    conn = sqlite3.connect(":memory:")
    db.create_schema(conn)
    db.insert_ref(conn, "main", None)
    
    # Insert required dependencies
    db.insert_tree(conn, "tree1")
    db.insert_commit(conn, "commit_xyz", "tree1", None, "AKN", "Msg", "2026-01-01")
    
    db.update_ref(conn, "main", "commit_xyz")
    assert db.get_ref(conn, "main") == "commit_xyz"

def test_head_initialization_and_checkout():
    conn = sqlite3.connect(":memory:")
    db.create_schema(conn)
    db.insert_ref(conn, "main", None)
    db.insert_ref(conn, "feature-x", None)
    
    db.init_head(conn, "main")
    assert db.get_head(conn) == "main"
    
    db.update_head(conn, "feature-x")
    assert db.get_head(conn) == "feature-x"

def test_staging_area_upsert():
    conn = sqlite3.connect(":memory:")
    db.create_schema(conn)
    db.insert_blob(conn, "blob_A", "data A")
    db.insert_blob(conn, "blob_B", "data B")
    db.insert_blob(conn, "blob_C", "data C")
    
    # Stage two distinct files
    db.stage_file(conn, "main.py", "blob_A", "2026-01-01")
    db.stage_file(conn, "utils.py", "blob_B", "2026-01-01")
    
    # Re-stage main.py with new content (upsert)
    db.stage_file(conn, "main.py", "blob_C", "2026-01-02")
    
    files = db.get_staged_files(conn)
    assert len(files) == 2
    assert ("main.py", "blob_C") in files
    assert ("utils.py", "blob_B") in files

def test_transaction_rollback():
    conn = sqlite3.connect(":memory:")
    db.create_schema(conn)
    db.insert_blob(conn, "blob1", "data")
    
    try:
        with db.transaction(conn):
            db.stage_file(conn, "fileA.txt", "blob1", "time")
            # Simulate a crash or exception mid-transaction
            raise Exception("Force an artificial failure")
    except Exception:
        pass
        
    # The transaction should have rolled back the stage_file operation
    files = db.get_staged_files(conn)
    assert len(files) == 0