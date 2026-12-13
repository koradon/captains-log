#!/usr/bin/env python3
"""
WTF (What The Fault) - Quick log entry tool for Captain's Log

WTF - Quick log entry tool for issues and bugs
Usage: wtf "What broke or got weird"
"""

import sys
from datetime import date
from pathlib import Path

# Domain imports
from src import cli_logging
from src.config import load_config
from src.entries import EntryProcessor
from src.git import GitOperations
from src.git.publish_lock import publish_lock
from src.logs import LogManager
from src.projects import ProjectFinder
from src.publication import publish_manual_entry, warn_unpublished


def add_wtf_entry(entry_text: str):
    """Add a manual entry to the daily log under 'What Broke or Got Weird' section.

    Args:
        entry_text: Text for the wtf entry
    """
    # Load configuration
    warn_unpublished()
    config = load_config()

    # Find project from current working directory
    project_finder = ProjectFinder(config)
    cwd = Path.cwd()
    project = project_finder.find_project(str(cwd))

    # Get log file information
    log_manager = LogManager(config)
    log_info = log_manager.get_log_file_info(project)

    # Hold the repo lock across pull, save, and publish.
    with publish_lock(log_info.log_repo_path):
        # Pull remote changes before reading the log, so a push made from
        # another machine (or directly on GitHub) is already reflected in
        # what we load and merge into below.
        if log_info.has_git_repo and log_info.log_repo_path:
            GitOperations(log_info.log_repo_path).pull()

        # Load existing log data
        log_data = log_manager.load_log(log_info)

        # Process the manual entry
        entry_processor = EntryProcessor()

        # Get current "What Broke" entries
        wtf_entries_before = len(log_data.what_broke)

        # Format and add the manual entry
        formatted_entry = entry_processor.formatter.format_manual_entry(entry_text)
        log_data.add_what_broke_entry(formatted_entry)

        # Check if entry was actually added (avoid duplicates)
        if len(log_data.what_broke) > wtf_entries_before:
            # Save the updated log
            log_manager.save_log(log_info, log_data)

            # Commit and push if we have a git repository
            if log_info.has_git_repo and log_info.log_repo_path:
                git_ops = GitOperations(log_info.log_repo_path)
                commit_message = (
                    f"Add WTF entry to {project.name} logs "
                    f"for {date.today().isoformat()}"
                )
                if not publish_manual_entry(
                    git_ops, log_info.log_repo_path, commit_message
                ):
                    sys.exit(1)

            cli_logging.success(f"Added WTF entry to {project.name} log: {entry_text}")
        else:
            cli_logging.warning(
                f"Entry already exists in {project.name} log: {entry_text}"
            )


def main():
    """Main entry point for the wtf script."""
    try:
        args, log_level = cli_logging.split_log_level_args(sys.argv[1:])
    except ValueError as exc:
        cli_logging.error(str(exc))
        sys.exit(1)
    cli_logging.configure_log_level(log_level)

    # Check for version flag
    if len(args) > 0 and args[0] in ("--version", "-v"):
        from . import __version__

        print(f"Captain's Log (wtf) v{__version__}")
        sys.exit(0)

    if len(args) < 1:
        print('Usage: wtf "What broke or got weird"')
        print('       wtf --log-level debug "What broke or got weird"')
        print('Example: wtf "API endpoint started returning 500 errors"')
        sys.exit(1)

    # Join all arguments to allow for entries without quotes
    entry_text = " ".join(args)

    if not entry_text.strip():
        print("Error: Entry text cannot be empty")
        sys.exit(1)

    try:
        cli_logging.verbose("Processing WTF entry update...")
        add_wtf_entry(entry_text)
    except Exception as e:
        cli_logging.error(f"Error adding entry: {e}")
        cli_logging.debug(
            f"Debug context: cwd={Path.cwd()}, log_level={cli_logging.get_log_level()}"
        )
        sys.exit(1)


if __name__ == "__main__":
    main()
