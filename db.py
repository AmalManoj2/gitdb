import sqlite3
import contextlib

def get_connection(repo_db_path):
    conn = sqlite3.connect(repo_db_path)
    conn.execute("PRAGMA foreign_keys = ON")
    return conn

def create_schema(conn):
    with contextlib.closing(conn.cursor()) as cursor:
        cursor.executescript("""
            BEGIN; 
            CREATE TABLE IF NOT EXISTS blobs(
                        blob_id TEXT PRIMARY KEY,
                        content TEXT NOT NULL,
                        created_at DATETIME DEFAULT CURRENT_TIMESTAMP
                       );
        
            CREATE TABLE IF NOT EXISTS trees(
                       tree_id TEXT PRIMARY KEY,
                       created_at DATETIME DEFAULT CURRENT_TIMESTAMP
                       );
            
            CREATE TABLE IF NOT EXISTS tree_entries(
                            entry_id INTEGER PRIMARY KEY AUTOINCREMENT,
                            tree_id TEXT REFERENCES trees(tree_id) ON DELETE CASCADE,
                            blob_id TEXT REFERENCES blobs(blob_id) ON DELETE CASCADE,
                            filename TEXT
                       );
            
            CREATE TABLE IF NOT EXISTS commits(
                        commit_id TEXT PRIMARY KEY,
                        tree_id TEXT REFERENCES trees(tree_id) ON DELETE CASCADE,
                        parent_id TEXT REFERENCES commits(commit_id) ON DELETE SET NULL,
                        author TEXT NOT NULL,
                        message TEXT NOT NULL,
                        timestamp DATETIME DEFAULT CURRENT_TIMESTAMP 
                       );
            
            CREATE TABLE IF NOT EXISTS refs(
                       ref_name TEXT PRIMARY KEY,
                       commit_id TEXT REFERENCES commits(commit_id) ON DELETE CASCADE
                       );
            
            CREATE TABLE IF NOT EXISTS HEAD(
                       ref_name TEXT REFERENCES refs(ref_name) ON DELETE CASCADE
                       );

            CREATE TABLE IF NOT EXISTS staging_area(
                            stage_id INTEGER PRIMARY KEY AUTOINCREMENT,
                            filename TEXT UNIQUE,
                            blob_id TEXT REFERENCES blobs(blob_id) ON DELETE CASCADE,
                            staged_at DATETIME DEFAULT CURRENT_TIMESTAMP
                            
                       );
            COMMIT;
        """)
        
def insert_blob(conn, blob_id, content):
    with contextlib.closing(conn.cursor()) as cursor:
        cursor.execute("INSERT OR IGNORE INTO blobs (blob_id, content) VALUES (?, ?)", (blob_id, content))
        conn.commit()

def get_blob(conn, blob_id):
    with contextlib.closing(conn.cursor()) as cursor:
        cursor.execute("SELECT content FROM blobs WHERE blob_id=?", (blob_id,))
        result=cursor.fetchone()
        return result[0] if result else None
    
def insert_tree(conn, tree_id):
    with contextlib.closing(conn.cursor()) as cursor:
        cursor.execute("INSERT INTO trees (tree_id) VALUES (?)", (tree_id,))
        conn.commit()

def insert_tree_entry(conn, tree_id, blob_id, filename):
    with contextlib.closing(conn.cursor()) as cursor:
        cursor.execute("INSERT INTO tree_entries (tree_id, blob_id, filename) VALUES (?, ?, ?)", (tree_id, blob_id, filename))
        conn.commit()

def get_tree_entries(conn, tree_id):
    with contextlib.closing(conn.cursor()) as cursor:
        cursor.execute("SELECT filename,blob_id FROM tree_entries WHERE tree_id=? ORDER BY filename", (tree_id,))
        return cursor.fetchall()

def insert_commit(conn, commit_id, tree_id, parent_id, author, message, timestamp):
    conn.execute(
        "INSERT INTO commits (commit_id, tree_id, parent_id, author, message, timestamp) VALUES (?, ?, ?, ?, ?, ?)",
        (commit_id, tree_id, parent_id, author, message, timestamp)
    )

def get_commit(conn, commit_id):
    cursor = conn.execute(
        "SELECT commit_id, tree_id, parent_id, author, message, timestamp FROM commits WHERE commit_id = ?",
        (commit_id,)
    )
    row = cursor.fetchone()
    if row:
        return {
            "commit_id": row[0],
            "tree_id": row[1],
            "parent_id": row[2],
            "author": row[3],
            "message": row[4],
            "timestamp": row[5]
        }
    return None

def get_parent_id(conn, commit_id):
    cursor = conn.execute("SELECT parent_id FROM commits WHERE commit_id = ?", (commit_id,))
    row = cursor.fetchone()
    return row[0] if row else None

def insert_ref(conn, ref_name, commit_id=None):
    conn.execute(
        "INSERT INTO refs (ref_name, commit_id) VALUES (?, ?)",
        (ref_name, commit_id)
    )

def update_ref(conn, ref_name, commit_id):
    conn.execute(
        "UPDATE refs SET commit_id = ? WHERE ref_name = ?",
        (commit_id, ref_name)
    )

def get_ref(conn, ref_name):
    cursor = conn.execute("SELECT commit_id FROM refs WHERE ref_name = ?", (ref_name,))
    row = cursor.fetchone()
    return row[0] if row else None

def list_refs(conn):
    cursor = conn.execute("SELECT ref_name, commit_id FROM refs")
    return cursor.fetchall()

def init_head(conn, ref_name):
    conn.execute("INSERT INTO HEAD (ref_name) VALUES (?)", (ref_name,))

def get_head(conn):
    cursor = conn.execute("SELECT ref_name FROM HEAD")
    row = cursor.fetchone()
    return row[0] if row else None

def update_head(conn, ref_name):
    conn.execute("UPDATE HEAD SET ref_name = ?", (ref_name,))

def stage_file(conn, filename, blob_id, staged_at):
    conn.execute(
        "INSERT OR REPLACE INTO staging_area (filename, blob_id, staged_at) VALUES (?, ?, ?)",
        (filename, blob_id, staged_at)
    )

def get_staged_files(conn):
    cursor = conn.execute("SELECT filename, blob_id FROM staging_area")
    return cursor.fetchall()

def clear_staging_area(conn):
    conn.execute("DELETE FROM staging_area")

@contextlib.contextmanager
def transaction(conn):
    conn.execute("BEGIN")
    try:
        yield
        conn.commit()
    except Exception:
        conn.rollback()
        raise