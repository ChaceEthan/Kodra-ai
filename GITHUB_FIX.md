# Kodra GitHub fix flow (issue → PR)

Give Kodra a GitHub issue (or a free-text task); it clones the repo,
runs the agent loop in that clone, and opens a pull request with the
fix for you to review. Nothing is ever pushed to the default branch —
the only branch pushed is `kodra/fix-issue-N` (or `kodra/fix-<slug>`
for `--task`), and you merge the PR yourself.

The agent brain is `KODRA_AGENT_PROVIDER=gemini` by default, `kodra`
for the experimental local checkpoint, or `hybrid` (KodraGPT first,
then external fallback). In `gemini` and `hybrid` modes the external
brains form a fallback chain — **Gemini → Groq → OpenRouter** (only
providers whose key is set) — so a Gemini free-tier quota failure
(HTTP 429) moves on instead of failing the fix.
Job results report `provider_mode` and `last_brain`. Mutating agent tools are
auto-approved **only inside the temporary clone**; `run_terminal`
stays disabled. If the agent makes no changes, no PR is opened.

## 1. Create the tokens

**GitHub token** — a fine-grained personal access token scoped to the
repository you want Kodra to fix:

1. GitHub → Settings → Developer settings → Fine-grained tokens →
   Generate new token.
2. Repository access: **Only select repositories** → pick the repo.
3. Repository permissions:
   - **Contents: Read and write** (clone + push the fix branch)
   - **Pull requests: Read and write** (open the PR)
   - **Issues: Read-only** (fetch the issue)
   - (Metadata: Read-only is added automatically.)
4. Generate and copy the token. Treat it like a password: it lives
   only in your environment, never in code, chat, or git history.
   Kodra never prints it and redacts it from error messages.

**Gemini key** — your existing Google AI Studio key (`GEMINI_API_KEY`),
same as the Agent CLI / Agent Chat.

**Groq / OpenRouter keys (optional, free)** — fallbacks for when the
Gemini free quota runs out. Get a free key at
[console.groq.com](https://console.groq.com) (`GROQ_API_KEY`, default
model `llama-3.3-70b-versatile`, override with `GROQ_MODEL`) and/or
[openrouter.ai](https://openrouter.ai) (`OPENROUTER_API_KEY`, default
model `openrouter/free`, override with
`OPENROUTER_MODEL`). Add whichever you create to Render →
**Environment** (same place as `GEMINI_API_KEY`); never commit them.

## 2. Run it

```bash
cd kodra-core
export GITHUB_TOKEN=<your fine-grained PAT>
export GEMINI_API_KEY=<your Gemini key>

# Fix an issue (branch kodra/fix-issue-42, PR body contains "Fixes #42")
python -m agent.github_fix --repo owner/name --issue 42

# Or a free-text task (branch kodra/fix-fix-the-login-bug)
python -m agent.github_fix --repo owner/name --task "fix the login bug"

# Preview only: run the agent, list changed files, push/open nothing
python -m agent.github_fix --repo owner/name --issue 42 --dry-run
```

Options: `--base <branch>` (default: the repo's default branch,
usually `main`), `--max-steps N` (default 20), `--model <name>`,
`--provider gemini|kodra|hybrid`, `--keep-workspace` (keep the
temporary clone to inspect it).

On success it prints the pull request URL. Review the diff on GitHub
and merge it yourself. Kodra merges only when you explicitly enable
auto-merge for that one task (`--auto-merge` on the CLI, or
**Open PR + Auto-merge** in the chat chip): then the PR is
squash-merged into the base branch right after opening, without
review. Auto-merge is off by default, never applies to a dry run,
and is cleared after each task; if the merge fails (conflicts or
checks) the PR stays open for your review.

## Safety notes

- The token is passed to git through the child-process environment
  (`http.extraheader`), never in the clone URL or command line.
- Pushing to the base/default branch is refused in code, and the
  current branch is re-checked immediately before pushing.
- `--dry-run` stops before commit/push/PR, so you can see what the
  agent would change first.
- The clone is shallow and temporary (deleted afterwards unless
  `--keep-workspace`).

## Dashboard (no terminal)

The same flow lives inside the Kodra chat — there is no separate
GitHub Fix page. Tap **+** in the composer (or **Fix a GitHub repo**
in the sidebar), pick a repository from the chip that attaches above
the composer (loaded with the server token; typing `owner/name`
manually is still available), choose **Dry run**, **Open PR**, or **Open PR + Auto-merge** on
the chip, describe the task in the chat, and send. Kodra runs the
job on the server and reports progress, changed files, and the
opened PR as chat messages; the result stays in the chat history.
(Fixing by issue number is still available via the CLI/API below.)

Server setup (once): in Render → your Kodra service → **Environment**,
add `GITHUB_TOKEN` with the fine-grained PAT from step 1 above
(`GEMINI_API_KEY` and `KODRA_API_KEY` are already there; optionally
also `GROQ_API_KEY` / `OPENROUTER_API_KEY` for quota fallback), then
let it
redeploy. The dashboard asks for `KODRA_API_KEY` once, like Agent Run
mode. The GitHub token never goes through the browser.

API: `GET /api/github/repos` lists the repos the token can access
(`full_name`, `private`, `default_branch`, `updated_at`; API key
required, 503 if `GITHUB_TOKEN` is unset).
`GET /api/github/issues?repo=owner/name` lists that repo's open
issues (`number`, `title`, `updated_at`; pull requests excluded;
same auth/503, 422 for a malformed repo).
`POST /api/github/fix` `{repo, issue?, task?, dry_run, auto_merge}` (API key
required, 202 + job id; 409 if a job is already running, 503 if
`GITHUB_TOKEN` is unset), then poll `GET /api/github/fix/{job_id}`
for `queued|running|done|error`, the PR URL, and changed files. Jobs
are in-memory — a server restart forgets them, but an opened PR stays
on GitHub.
