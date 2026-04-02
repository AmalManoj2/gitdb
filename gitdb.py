import argparse
import cli

def main():
    parser = argparse.ArgumentParser(
        prog="gitdb",
        description="GitDB: SQL-backed version control"
    )
    subparsers = parser.add_subparsers(dest="command")

    subparsers.add_parser("init")

    add_parser = subparsers.add_parser("add")
    add_parser.add_argument("filename")

    commit_parser = subparsers.add_parser("commit")
    commit_parser.add_argument("-m", "--message", required=True)

    subparsers.add_parser("log")

    branch_parser = subparsers.add_parser("branch")
    branch_parser.add_argument("name", nargs="?")
    branch_parser.add_argument("--list", action="store_true")

    checkout_parser = subparsers.add_parser("checkout")
    checkout_parser.add_argument("branch")

    args = parser.parse_args()

    if args.command == "init":
        cli.cmd_init()
    elif args.command == "add":
        cli.cmd_add(args.filename)
    elif args.command == "commit":
        cli.cmd_commit(args.message)
    elif args.command == "log":
        cli.cmd_log()
    elif args.command == "branch":
        cli.cmd_branch(args.name, args.list)
    elif args.command == "checkout":
        cli.cmd_checkout(args.branch)
    else:
        parser.print_help()

if __name__ == "__main__":
    main()
