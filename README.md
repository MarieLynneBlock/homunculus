# ![Homunculus. Mostly supervised.](.github/assets/banner.svg)

*Homunculus*, "little man": the small person whom alchemists hoped to grow in a
flask. This one lives in a single Python file. Give him instructions, two tools
and a folder, and he works until he has an answer or runs out of turns. He writes
down everything he does. He does not leave the flask.

There is no framework inside, only a loop: ask the model, run the tools it asks
for, return the results, and repeat. He runs an agent. He does not judge one.

## Run it

You need [uv](https://docs.astral.sh/uv/) and a Claude API key. **A run costs
money.** The agent edits files in place, so give him a copy of the example:

```sh
cp .env.example .env              # then put your key in .env
cp -R example workspace
uv run --env-file .env homunculus.py agents/proofreader.md "Do the task in TASK.md" --workspace workspace
```

Keep the key in `.env` rather than exporting it: Claude Code can pick up an
exported key too, and would then use it instead of your subscription.

`--model` and `--max-turns` override the agent file. Without either, the model is
Claude Opus 5.6 and the limit is 10 turns. Claude Opus 5.6 needs 30-day data
retention.

`--budget <tokens>` stops the run when it has used that many tokens: input, output and
both kinds of cache, added up. Without it there is no such limit. Homunculus knows no
prices, so the budget is in tokens and not in money. It only learns what a reply used
when the reply is there, so a run can pass its budget by one reply. The tools of that
reply do not run.

`--rules <file>` puts a [gate](#the-gate) in front of the tools.

`--review` shows you [all changes at the end](#the-review), to keep or to put back.

`--handover` leaves [a note for the next run](#the-handover), and `--continue <note>` starts
from one.

`--logs <folder>` writes the log somewhere else than the usual folder, which is
[outside this repository](#where-it-keeps-things).

| Exit code | Meaning |
|---|---|
| 0 | The agent finished with an answer |
| 2 | It did not: it ran out of turns or budget, you put its changes back, it stopped for another reason, or the run could not start |

There is no exit code 1. In the other tools of the loop that means "done, and something
was found", and Homunculus does not judge.

Add `--json` for a result that another tool can read. It replaces the answer on the
standard output, and every field is always there:

```json
{
  "format": "homunculus-result-1",
  "result": "done",
  "reason": "final_answer",
  "text": "The three typos are fixed.",
  "turns": 4,
  "tokens": {"input": 5200, "output": 310, "cache_read": 0, "cache_write": 0},
  "model": "claude-opus-5-6",
  "log": "/path/to/logs/20261230-101500-ab12.jsonl",
  "problem": null
}
```

`result` is `done`, `not_done` or `problem`. `reason` is why the run stopped, as in the
log. The example above is made up to show the form.

The tests are free. They need no key, and no network once uv has installed the
packages:

```sh
uv run -m unittest discover tests
```

## The agent file

A Markdown file: the frontmatter holds the settings, the rest is the system
prompt. Files for Claude Code and for GitHub Copilot both work.

| The file lists | The agent gets |
|---|---|
| `Read`, `read`, `read/readFile` | `read_file` |
| `Edit`, `MultiEdit`, `edit`, `edit/editFiles` | `edit_file` |
| `*` | both |
| anything else | nothing, and you are told |

- No `tools` line means no tools. Claude Code and Copilot would give all of them.
- `Write` is not supported, because `edit_file` cannot create or overwrite a file.
  Nor is an entry with a limit, such as `Read(docs/**)`.
- `model`, `maxTurns` and `disallowedTools` work too. Other settings are ignored
  and reported.
- A setting that is there twice is refused, because YAML would keep the last one without
  a word.
- `model` can be a Claude model ID, `opus`, `sonnet`, `haiku` or `fable`. Any other
  name runs on the default model. In a list, only the first name counts.

## The gate

The agent file says which tools an agent has. With `--rules`, a YAML file also says on
which files it may use them:

```yaml
read_file:
  allow: ["*"]
edit_file:
  refuse: ["prices/*"]
  ask: ["README.md"]
  allow: ["*.md"]
```

- `refuse` goes before `ask`, and `ask` before `allow`. What no rule names is refused.
- A path starts at the top of the workspace. `*` also covers the folders below, so
  `*.md` is every Markdown file and `prices/*` is everything under `prices`.
- The gate looks at where a path ends up, after `..` and symlinks. Capitals and the way an
  accent is written make no difference.
- `ask` shows you the call and waits. Only `y` allows it, and only that one call. Without a
  terminal nobody can answer, so the call is refused.
- A refused call goes back to the model as a failed one, and the run goes on.
- Rules with a mistake in them, or inside the workspace, stop the run before it starts.

Without `--rules` there is no gate, and the agent may use its tools on the whole workspace.

## The review

With `--review`, a run ends with one diff of everything the agent changed, and one
question:

- `y` keeps all of it.
- `n` puts every file back as it was before the run. The run then ends with `put_back`
  and exit code 2, because the work is gone.

A run that stopped early is reviewed too, and keeps its own reason. If nothing changed,
there is no question. Without a terminal, or when you stop the review with Ctrl+C, the
changes stay and the log says so.

It goes well with `--rules`: allow what is safe, ask about little, and look at the whole
once.

## The handover

With `--handover`, a run leaves a note in the folder for notes. The next run starts from
it, with `--continue` in place of the task:

```sh
uv run --env-file .env homunculus.py agents/proofreader.md "Do the task in TASK.md" --workspace workspace --handover
uv run --env-file .env homunculus.py agents/proofreader.md --workspace workspace --continue <note>
```

The note is a Markdown file. You can read it, and correct it before you go on.

- **The facts**, at the top, come from Homunculus: the task, the run and the one before it,
  why it stopped, the review, and the files changed so far with a fingerprint of each.
- **The account**, below them, is what the agent says is done and left. Nobody checked it,
  and the next agent is told so.

If the run finished, its answer is the account. If it ran out of turns or budget, it gets
one more question. None of its tools run after that, but the reply costs tokens, also when
the budget is gone. After an error or Ctrl+C there are only facts.

A continued run is a new run, with an id of its own. Its options are its own too: give
`--rules`, `--review`, `--budget` and `--handover` again if you want them. You and the agent
are told which files are not as the last run left them.

## The log

Each run writes `<run>.jsonl` in the folder for logs, one JSON line per step:

| `type` | What it records |
|---|---|
| `start` | The name of this form of log, `homunculus-log-1`. The `runner` and its `revision`: a fingerprint of `homunculus.py`, so that two runs can be told to come from the same loop. Then the agent, its tools, what it did not get, the turn limit, the `budget` in tokens if there is one, the `gate` with its `rules` and their `revision` if there is one, and the task. For a run that goes on from a note, also the run it `continues` and the `message` it began with |
| `reply` | The model that answered, its text, why it stopped, the tokens, and the `settings` that were sent besides the messages. The question for a handover has the `purpose` `handover` |
| `tool_call` | The tool and its input |
| `tool_result` | Whether it worked, and the result or the error. With a gate also `gate`: the `decision`, the `rule` behind it, or `null` if no rule named the file, and the `answer` if you were asked: `yes`, `no` or `nobody`. It is not there when the call failed before the gate |
| `review` | Only with `--review`: your `answer`, which is `keep`, `put_back`, `nobody`, `interrupted`, `error`, or `null` if nothing changed. The files that the run `changed`, and those that are `still_changed` after the review |
| `handover` | Only with `--handover`: where the `note` is, and the `problem` if something went wrong with it |
| `end` | Why the run stopped, and all tokens together |

A run ends with `final_answer`, `turn_limit`, `budget`, `interrupted`, `error`, `put_back`, or the
model's own reason, such as `max_tokens` or `refusal`.

## Where it keeps things

Outside this repository, in `~/.bibliotheca/homunculus`, so that a new clone or a cleaned
checkout loses nothing:

| Folder | What |
|---|---|
| `logs/` | The log of every run |
| `notes/` | The notes of runs with `--handover` |

Set `HOMUNCULUS_HOME` to use another folder. Nothing there is in git. To have it on another
computer too, keep `~/.bibliotheca` in a private repository or in a folder that is synced:
it holds what agents read and wrote, so it does not belong in a public place.

A `logs/` folder inside this repository is from an older version. It is no longer
written to, and git still ignores it.

## Limits

- The log keeps file contents in full. Do not put secrets in a workspace.
- The workspace check covers `..` and symlinks, not hard links, nor another program
  that swaps files during a run. It is a fence, not a sandbox.
- The tools read UTF-8 text files up to 100 kB. They cannot list, create or delete
  files, so name the files in the task.
- The gate judges one call at a time, by its tool and its path. It does not judge what an
  edit says. Something typed before a question appears can count as the answer.
- The review holds the old files in memory. If the program is killed, nothing is put back,
  but the log still has every edit. A file that you change while the question is there is
  left alone, and named.
- Do not use `--review` for a run that Lapis judges: when you put the work back, Lapis
  says that the agent did not do the job.
- On the last turn the tools still run, but the model does not see the results.
- The budget counts tokens, not money, and a cached token counts as much as any other.
  It is checked after each reply, so the last reply can go over it. Without `--budget`
  only the turn limit stops a run.
- One agent, one task and one vendor. For another vendor, write a function like
  `ask_claude` and pass it to `run_agent`.
