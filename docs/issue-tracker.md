# Issue tracker

This repo tracks issues in **GitHub Issues** on [M0WUT/p0004-sw-002_claude-firmware](https://github.com/M0WUT/p0004-sw-002_claude-firmware/issues). (Until 2026-11-25 it used local Markdown files in `issues/`; that history is in git.)

Agents use the `gh` CLI, with its own login. It must have the parent and blocker options below: 2.106.0, from [GitHub's apt repo](https://github.com/cli/cli/blob/trunk/docs/install_linux.md), does. Ubuntu's 2.46.0 doesn't, and can't `gh issue view` either. `{owner}/{repo}` below is literal: `gh api` fills it in from the checkout. **Never print a token.**

## Wayfinding operations

- **Map**: an issue labelled `wayfinder:map`. The current map is [#1 GTE Core firmware](https://github.com/M0WUT/p0004-sw-002_claude-firmware/issues/1).
- **Tickets**: GitHub **sub-issues** of the map, each labelled with exactly one of `wayfinder:research`, `wayfinder:prototype`, `wayfinder:grilling` or `wayfinder:task`. No other labels.
- **Blocking**: GitHub's native issue dependencies ("blocked by"). A ticket is unblocked when every issue blocking it is closed.
- **Claim**: assign the ticket to the dev driving the map before any work: `gh issue edit N --add-assignee M0WUT`.
- **Frontier**: open, unblocked, unassigned sub-issues of the map:
  ```sh
  gh api --paginate 'repos/{owner}/{repo}/issues/1/sub_issues?per_page=100' -q '.[] | select(.state == "open" and (.assignees | length) == 0 and .issue_dependencies_summary.blocked_by == 0) | "#\(.number) \(.title)"'
  ```
  `issue_dependencies_summary.blocked_by` counts open blockers only. A ticket's blockers, open and closed: `gh issue view N --json blockedBy`.
- **Resolve**: post the answer as a resolution comment, then close as completed: `gh issue comment N --body-file answer.md && gh issue close N --reason completed`. Then edit the map's *Decisions so far* to add `- [<title>](<issue URL>): <gist>`.
- **New tickets**: `gh issue create --title "<title>" --label wayfinder:<type> --body-file body.md --parent 1 --blocked-by N,N` creates the issue, adds it to the map and wires the blockers in one go. When creating several tickets that block each other, create them all first, then wire them with `gh issue edit N --add-blocked-by BLOCKER`.
- **Research findings** go on a `research/<slug>` branch, which is never merged. The ticket's resolution links to it.
- **Map edits** (Destination, Notes, Not yet specified, Out of scope) are edits to the map issue's body.
