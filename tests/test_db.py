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