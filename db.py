import sqlite3

def get_connection(repo_db_path):
    conn = sqlite3.connect(repo_db_path)
    conn.execute("PRAGMA foreign_keys = ON")
    return conn