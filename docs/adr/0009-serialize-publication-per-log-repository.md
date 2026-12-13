# Serialize publication per log repository

## Status

accepted

## Context

Each post-commit hook starts a background updater. Several updaters for one log
repository pulled and committed at the same time. Git then refused the pull
because another run's uncommitted log edits would be overwritten, and its advice
included `git reset --hard`. That advice was printed verbatim, which read as if
Captain's Log had reset the worktree. Union merge still reconciles committed
edits from different machines; it does not stop two processes on one machine
from racing before either has committed.

## Decision

We will take an exclusive `fcntl.flock` on a lock file under
`~/.captains-log/locks`, keyed by the resolved log repository path, and hold it
across pull, save, and push. A second run waits. The hook process itself stays
backgrounded and does not take the lock. Git's suggested `$ ` commands are
logged as advice that Captain's Log did not run.

## Consequences

Publishers on one machine no longer race on a log repository. A crashed holder
releases the lock when its process exits, because `flock` is tied to the open
file. Cross-machine sync is unchanged and still uses pull plus union merge.
`replay-pending` can send unpublished pending records through this same path.

## Related

- [Publication specification](../specs/20261020-publication-reliability.md)
- [Observable publication](0008-observable-post-commit-publication.md)
