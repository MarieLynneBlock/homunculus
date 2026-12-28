# Homunculus

The full instructions are in [AGENTS.md](../AGENTS.md). Read that file before
you start, unless it is already in your context. It lists which file in
[instructions/](instructions/) to read for each task.

The critical rules, for tools that cannot open it:

- This book has its own git repository and GitHub remote. Commit and push from this
  folder only, and never add it to the parent `bibliotheca` repository.
- A run with a real model costs money. Ask the user before every one.
- Never print, log or commit an API key. Never commit `logs/` or
  `workspace/`, and do not open them unless asked.
- An agent never gets a tool that its file does not list, and its tools never
  leave the workspace.
- Only `ask_claude` knows the Claude API. No framework, and no new dependency
  without asking.
- Do not run `git init`, commit or push unless asked. No AI attribution in commits
  or pull requests.
- Check: `uv run -m unittest discover tests`
