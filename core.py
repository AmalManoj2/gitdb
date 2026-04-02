import os

def get_repo_path():
    current = os.getcwd()
    while True:
        candidate = os.path.join(current, ".gitdb", "repo.db")
        if os.path.exists(candidate):
            return candidate
        parent = os.path.dirname(current)
        if parent == current:
            raise Exception("fatal: not a gitdb repository")
        current = parent