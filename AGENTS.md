# Homunculus

Read [README.md](README.md) first, then [homunculus.py](homunculus.py). The code
is one file, in the order in which a run happens.

## Always

- A run with a real model costs money. Ask the user before every one. The tests
  need no key and no network.
- Never print, log or commit an API key. The key comes from the environment.
- Do not open or quote `~/.bibliotheca/homunculus`, `logs/` or `workspace/` unless
  asked, and never commit them. A log holds everything the agent read.
- Logs go to the home folder, outside this repository. Never make a folder inside the
  repository the default again: a new clone would lose it.
- An agent never gets a tool that its file does not list. Report what is not
  supported; do not replace it with something close.
- Both tools stay inside the workspace, also through `..` and symlinks. A change
  to `find_file` needs a test that tries to escape.
- The gate fails closed: what no rule names, what nobody answers and what cannot be read
  is refused. A change to it needs a test that tries to get past it.
- In the log, a `tool_result` directly follows its `tool_call`, and `end` is the last line.
  Other tools read it that way.
- The review never loses work without a clear `n`: no answer keeps the changes. It never
  writes over what somebody else changed.
- In a note, the facts come from code and never from the agent. Its account is always marked
  as unchecked, for the reader and for the next agent.
- `tests/agent-files` is a copy that other books have too. Change a file or an
  expectation there only together with the other copies, and add a file for every new
  way to write an agent file. A new name for a tool goes into `expected.json` first.
- A failed tool call goes back to the model. It never stops the run.
- Other tools read the log. Taking away a field that the README lists, or changing what
  it means, needs a new `format` name in the `start` line. A new field does not.
- The log says what ran: the revision of this file, the tools, the model of each reply
  and the settings that were sent. A new setting that shapes the answer goes into
  `settings`.
- Exit codes: 0 when the agent finished, 2 when it did not or the run could not start.
  The JSON result says the same. A change to its fields needs a new `format` name.
- Only `ask_claude` knows the Claude API. The loop, the tools and the log do not.
- Look up API details and model names in the current documentation. Do not rely
  on memory.
- Keep it one code file that can be read in one sitting. No framework, and no new
  dependency without asking.
- Out of scope unless asked: judging an agent, shell access, memory, several
  agents, a dashboard.
- Nothing may depend on one tool: no hooks, slash commands or settings that only
  Claude Code or only Copilot understands.
- Use British spelling in prose. Plain names in the code: the Latin and the little
  man belong in the README.
- Do not run `git init`, commit or push unless asked.
- Check: `uv run -m unittest discover tests`

## Before you

Read the file for the task first. Not every tool loads these by itself.

| Before you | Read |
|---|---|
| Commit | [commits.instructions.md](.github/instructions/commits.instructions.md) |
| Create a branch | [branches.instructions.md](.github/instructions/branches.instructions.md) |
| Open or edit a pull request | [pull-requests.instructions.md](.github/instructions/pull-requests.instructions.md) |

The paths start at this book's root, the folder that holds `homunculus.py`.

## About these files

Edit this file first. `.claude/CLAUDE.md` is a symlink to it, for Claude Code.
`.github/copilot-instructions.md` points here and repeats the critical rules, for
Copilot tools that do not read `AGENTS.md`. Rules for one topic go in
`.github/instructions/`, with a row in the table above.
