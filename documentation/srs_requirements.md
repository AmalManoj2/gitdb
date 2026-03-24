# SRS Requirements

## Introduction

GitDB is a command-line version control system that replicates core Git functionality using SQLite as its storage backend.
Instead of Git's flat-file object store model, all version history is stored in relational tables, making it fully queryable using standard SQL.

This system will be implemented in Python3 using the `sqlite3` library.

Commands in scope: `init`, `add`, `commit`, `log`, `branch`, `checkout`

## Overall Description

GitDb will be a standalone CLI tool.
Each repository will be stored as a `.gitdb/repo.db` SQLite file in the project directory.

The system is organized into three layers:
- CLI Layer - parses user commands using `argparse`
- Core Logic Layer - handles hashing, tree construction, and commit chain traversal
- Database Layer - executes all SQL queries

## Functional Requirements

1. `gitdb init`
- Create a `.gitdb/repo.db` SQLite database in the current directory.
- Initialise all required tables on the first run itself.
- Create a default branch named `main` and set HEAD to point to it.
- Return an error if a repository already exists in the current directory.

2. `gitdb add <file>`
- Compute a SHA-256 hash of the file content and store it as a blob if it already doesn't exist.
- Record the `filename` and `blob_id` in the `staging_area` table.
- Return an error if the file doesn't exist.

3. `gitdb commit -m <message>`
- Build a tree record from all staged files.
- Create a commit record referencing the tree, parent commit, author, timestamp, and message.
- Update the current branch in the `refs` table to point to the new table.
- Clear the `staging_area` after a successful commit.
- The entire commit operation will be wrapped in a single database transaction.
- Return an error if the staging area is empty.

4. `gitdb log`
- Traverse the parent_id chain from HEAD and display each commit's hash, author, timestamp, and message in chronological order.
- Return an appropriate message if no commits exist yet.

5. `gitdb branch <name>`
- Create a new branch pointing to the current HEAD commit.
- Return an error if a branch with the same name already exists.
- List all branches when called with `--list`, highlighting the current branch.  

6. `gitdb checkout <branch>`
- Accept a branch name as input and update HEAD to reference the given branch.
- Return an error if the given branch doesn't exist.

## Non-Functional Requirements

- A failed commit will be fully rolled back; the database won't be left in an inconsistent state.
- All SQL queries will be parameterized to prevent SQL injection.
- The system shall provide a --help flag for every command.

## Database Schema

The following tables form the relational schema for GitDB.

### blobs

| Column | Type | Description |
| ------ | ---- | ----------- |
| blob_id | TEXT PK | SHA-256 hash of file content |
| content | TEXT | Raw file content |
| created_at | DATETIME | When blob was created |

### trees

| Column | Type | Description |
| ------ | ---- | ----------- |
| tree_id | TEXT PK | SHA-256 hash of the tree |
| created_at | DATETIME | When tree was created |

### tree_entries

| Column | Type | Description |
| ------ | ---- | ----------- |
| entry_id | INTEGER PK | Auto-increment ID
| tree_id | TEXT FK -> trees | Parent trees |
| blob_id | TEXT FK -> blobs | File content reference |
| filename | TEXT | Name of the file in this tree |

### commits

| Column | Type | Description |
| ------ | ---- | ----------- |
| commit_id | TEXT PK | SHA-256 hash of the commit |
| tree_id | TEXT FK -> trees | Root tree for this commit |
| parent_id | TEXT FK -> commits | Previous commit (NULL for first) |
| author | TEXT | Committing user |
| message | TEXT | Commit message |
| timestamp | DATETIME | Date and time of commit |

### refs

| Column | Type | Description |
| ------ | ---- | ----------- |
| ref_name | TEXT PK | Branch name |
| commit_id | TEXT FK -> commits | Commit this branch points to |

### HEAD

| Column | Type | Description |
| ------ | ---- | ----------- |
| ref_name | TEXT FK -> refs | Currently active branch name |

### staging_area

| Column | Type | Description |
| ------ | ---- | ----------- |
| stage_id | INTEGER PK | Auto-increment ID |
| filename | TEXT UNIQUE | Staged file path |
| blob_id | TEXT FK -> blobs | Content hash of staged file |
| staged_at | DATETIME | When file was staged |