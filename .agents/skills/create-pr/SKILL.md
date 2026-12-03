---
name: create-pr
description:
  Use when a branch's work is complete and ready to be proposed for review
  against main, or when the user asks to open a pull request.
---

# Create PR

Create a pull request for the current branch.

## Instructions

1. Run these commands in parallel to understand the current state:

   - `git status` (never use `-uall`)
   - `git diff --stat` (check for uncommitted changes)
   - `git branch --show-current` (current branch)
   - `git log --oneline main..HEAD` (all commits being PR'd)
   - `git diff main...HEAD --stat` (full diff summary against main)

2. If there are uncommitted changes, ask whether to commit first.

3. If the branch hasn't been pushed, push with `git push -u origin <branch>`.
   Remotes: in a plain clone `origin` is `uw-ssec/llmoxie`; in a fork clone
   `origin` is your fork and `upstream` is `uw-ssec/llmoxie`. In a fork clone,
   check that `gh repo set-default --view` prints `uw-ssec/llmoxie` (set it with
   `gh repo set-default uw-ssec/llmoxie`), so the PR targets the canonical
   repository.

4. Analyze ALL commits in the branch (not just the latest) to draft:

   - **Title**: Use conventional commit format: `type(scope): short description`
     (under 70 chars)
   - **Body**: `.github/pull_request_template.md`, filled in

5. Build the body from the template. Copy `.github/pull_request_template.md` to
   a scratch file outside the repository, keep every heading, replace each HTML
   comment with real, specific content (no placeholders; see
   [contribution-discipline.md](../../rules/contribution-discipline.md)):

   - **Summary**: what the PR does and why. Put `Closes #N` for the issue it
     closes; drop that line if there is none.
   - **Changes**: the specific changes, grouped by area if needed.
   - **Test plan**: tick only the boxes for checks you ran in this session, and
     paste the final lines of their output; add any other check you ran.
   - **AI assistance disclosure**: on an AI-assisted PR, tick the box and fill
     in **Harness / model** (the same `<harness>:<model>` token as the commits'
     `Assisted-by:` trailer), **I personally verified**, **Less certain about**,
     and **AI-generated portions**, and mark AI-written text.
   - **Notes for reviewer**: design decisions, trade-offs, known gaps.

6. Create the PR:

```bash
gh pr create --base main --title "type(scope): description" --body-file <filled-template>
```

7. Return the PR URL to the user.

## Title Convention

Use the same conventional commit types as the `commit` skill:

- `feat(scope):` for new features
- `fix(scope):` for bug fixes
- `refactor(scope):` for restructuring
- `docs(scope):` for documentation
- `chore(scope):` for maintenance

## Rules

- Keep title under 70 characters
- Always include a test plan with specific checkboxes
- Never create a PR from `main` to `main`
- If the branch name contains a hint (e.g., `feat/`, `fix/`), use that as the
  commit type
- On an AI-assisted PR, disclose it: fill the "AI assistance disclosure" section
  of `.github/pull_request_template.md`, and/or apply the `ai-assisted` label.
  AI-assisted commits carry an `Assisted-by: <harness>:<model>` trailer and
  never an agent-added `Signed-off-by:` — see the `commit` skill for the format
- NEVER add "Generated with" or similar marketing lines to PR titles or bodies.
  This is attribution, not promotion
- If the PR is large or complex, consider breaking it into smaller PRs with
  focused scope and clear dependencies
