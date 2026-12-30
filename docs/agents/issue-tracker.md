# Issue tracker: GitHub

Issues and specs for this repo live as GitHub issues in
`wangyongjing0128/BidMonitor-AI`. Use the `gh` CLI for all operations.

Always file issues in this fork, never in `zhiqianzheng/BidMonitor-AI`.
Because this is a fork, verify the target with
`gh repo view --json nameWithOwner` before the first issue creation in a
session. Use `--repo wangyongjing0128/BidMonitor-AI` whenever repository
resolution is ambiguous.

## Conventions

- **Create an issue**: `gh issue create --title "..." --body "..."`. Use a heredoc for multi-line bodies.
- **Read an issue**: `gh issue view <number> --json number,title,body,labels,comments`.
- **List issues**: `gh issue list --state open --json number,title,body,labels,comments --jq '[.[] | {number, title, body, labels: [.labels[].name], comments: [.comments[].body]}]'` with appropriate `--label` and `--state` filters.
- **Make an issue a sub-issue of a parent**: `gh issue create --parent <parent> ...`, or `gh issue edit <parent> --add-sub-issue <child>` afterwards (`gh` 2.94+). Older `gh`: `gh api --method POST repos/<owner>/<repo>/issues/<parent>/sub_issues -F sub_issue_id=<child-db-id>`. Without sub-issues, put `Part of #<parent>` at the top of the child body.
- **Blocking**: use GitHub's native issue dependencies. Add an edge with `gh issue create --blocked-by <n>,<n> ...` or `gh issue edit <child> --add-blocked-by <blocker>` (`gh` 2.94+). Older `gh`: `gh api --method POST repos/<owner>/<repo>/issues/<child>/dependencies/blocked_by -F issue_id=<blocker-db-id>`, using the blocker's numeric database id. Where dependencies aren't available, put `Blocked by: #<n>, #<n>` at the top of the child body.
- **Count open blockers**: `gh api repos/<owner>/<repo>/issues/<n> --jq .issue_dependencies_summary.blocked_by`.
- **Comment**: `gh issue comment <number> --body "..."`.
- **Apply / remove labels**: `gh issue edit <number> --add-label "..."` / `--remove-label "..."`.
- **Close**: post an explanation with `gh issue comment <number> --body "..."`, then `gh issue close <number>`.

## Pull requests as a triage surface

**PRs as a request surface: no.**

## When a skill says "publish to the issue tracker"

Create a GitHub issue in `wangyongjing0128/BidMonitor-AI`.

## When a skill says "fetch the relevant ticket"

Read it using the issue commands above.

## Wayfinding operations

The map is a single issue labelled `wayfinder:map`, with child issues as tickets.
Use native sub-issues and blocking dependencies where available; otherwise use
the task-list and `Part of` / `Blocked by` fallbacks described above.

Claim a ticket with `gh issue edit <n> --add-assignee @me`. Resolve it by
commenting the answer, closing the issue, and adding the resulting decision to
the parent map.
