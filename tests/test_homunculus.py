"""Tests with a scripted fake model: no network, no key, no cost."""

import contextlib
import functools
import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import anthropic
import httpx2

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import homunculus
from homunculus import Agent, AgentFileError, Log, Reply, ToolCall, load_agent, run_agent

BOTH = ["read_file", "edit_file"]
BOOK = Path(homunculus.__file__).resolve().parent


def calls(*tool_calls):
    """A reply that asks for tools, each given as (name, input)."""
    made = [ToolCall(f"call-{i}", name, args) for i, (name, args) in enumerate(tool_calls)]
    return Reply("", made, "tool_use", "fake", {"input": 10, "output": 5})


def answer(text="Done.", stop="final_answer"):
    return Reply(text, [], stop, "fake", {"input": 10, "output": 5})


class FakeModel:
    """Gives the scripted replies in order and keeps what it was sent."""

    def __init__(self, *script):
        self.script = list(script)
        self.seen = []

    def __call__(self, system, messages, tools, model):
        self.seen.append({"messages": list(messages), "tools": list(tools), "model": model})
        reply = self.script.pop(0)
        if isinstance(reply, BaseException):
            raise reply
        return reply


class TempFolder(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.workspace = self.root / "workspace"
        self.workspace.mkdir()
        self.note = self.workspace / "note.md"
        self.note.write_text("The kettel is on.\n")

    def run_script(self, *script, tools=BOTH, **options):
        self.model = FakeModel(*script)
        log = Log(self.root / "logs")
        agent = Agent("test", "Be helpful.", list(tools))
        result = run_agent(agent, "Fix the typo.", self.workspace, self.model, log, **options)
        self.log = [json.loads(line) for line in log.path.read_text().splitlines()]
        return result

    def results(self):
        return [line for line in self.log if line["type"] == "tool_result"]

    def load(self, text, name="agent.md"):
        path = self.root / name
        path.write_text(text)
        return load_agent(path)


class LoopTest(TempFolder):
    def test_reads_and_edits_a_file(self):
        edit = {"path": "note.md", "old_text": "kettel", "new_text": "kettle"}
        result = self.run_script(
            calls(("read_file", {"path": "note.md"})), calls(("edit_file", edit)), answer()
        )

        self.assertEqual(self.note.read_text(), "The kettle is on.\n")
        self.assertEqual((result.reason, result.text, result.turns), ("final_answer", "Done.", 3))
        self.assertEqual(
            [line["type"] for line in self.log],
            ["start", "reply", "tool_call", "tool_result"]
            + ["reply", "tool_call", "tool_result", "reply", "end"],
        )
        self.assertEqual([line["step"] for line in self.log], list(range(1, 10)))
        self.assertEqual(self.log[0]["format"], "homunculus-log-1")
        self.assertEqual(self.log[0]["runner"], "homunculus")
        self.assertRegex(self.log[0]["revision"], "^sha256:[0-9a-f]{64}$")
        self.assertEqual(self.log[0]["revision"], homunculus.revision())
        self.assertEqual([line["settings"] for line in self.log if line["type"] == "reply"],
                         [{}] * 3)
        self.assertEqual(self.results()[0]["content"], "The kettel is on.\n")
        self.assertEqual(self.log[5]["input"], edit)
        self.assertEqual(self.log[-1]["reason"], "final_answer")
        self.assertEqual(self.log[-1]["tokens"], {"input": 30, "output": 15})
        # The model saw the result of its first call.
        sent = self.model.seen[1]["messages"][-1]["results"]
        self.assertEqual(sent, [{"id": "call-0", "ok": True, "content": "The kettel is on.\n"}])

    def test_a_tool_the_agent_does_not_list(self):
        edit = {"path": "note.md", "old_text": "kettel", "new_text": "kettle"}
        self.run_script(calls(("edit_file", edit)), answer(), tools=["read_file"])
        self.assertEqual(self.model.seen[0]["tools"], ["read_file"])
        self.assertFalse(self.results()[0]["ok"])
        self.assertIn("not a tool of this agent", self.results()[0]["content"])
        self.assertIn("kettel", self.note.read_text())

    def test_failed_calls_go_back_to_the_model(self):
        self.note.write_text("same same")
        bad = [
            ("read_file", {"path": "missing.md"}),
            ("edit_file", {"path": "note.md", "old_text": "absent", "new_text": "x"}),
            ("edit_file", {"path": "note.md", "old_text": "same", "new_text": "x"}),
            ("edit_file", {"path": "note.md", "old_text": "", "new_text": "x"}),
            ("read_file", {}),
            ("read_file", {"path": 7}),
            ("read_file", {"path": "bad\0name"}),
        ]
        result = self.run_script(calls(*bad), answer())
        self.assertEqual(result.reason, "final_answer")
        sent = self.model.seen[1]["messages"][-1]["results"]
        self.assertEqual([item["ok"] for item in sent], [False] * len(bad))
        self.assertTrue(all(item["content"] for item in sent))
        self.assertEqual(self.note.read_text(), "same same")

    def test_turn_limit(self):
        read = calls(("read_file", {"path": "note.md"}))
        result = self.run_script(read, read, read, max_turns=2)
        self.assertEqual((result.reason, result.turns), ("turn_limit", 2))
        self.assertEqual(len(self.model.seen), 2)
        self.assertEqual(self.log[-1]["reason"], "turn_limit")

    def test_the_budget_stops_the_run_before_the_tools_of_that_reply(self):
        edit = calls(("edit_file", {"path": "note.md", "old_text": "kettel", "new_text": "kettle"}))
        spent = sum(edit.tokens.values())
        self.assertGreater(spent, 0)
        result = self.run_script(edit, edit, edit, budget=spent)
        self.assertEqual((result.reason, result.turns), ("budget", 1))
        self.assertEqual(len(self.model.seen), 1)
        self.assertEqual(self.note.read_text(), "The kettel is on.\n")
        self.assertEqual((self.log[0]["budget"], self.log[-1]["reason"]), (spent, "budget"))

    def test_a_budget_that_is_not_used_up_changes_nothing(self):
        read = calls(("read_file", {"path": "note.md"}))
        spent = sum(read.tokens.values()) + sum(answer("Done.").tokens.values())
        result = self.run_script(read, answer("Done."), budget=spent + 1)
        self.assertEqual((result.reason, result.turns), ("final_answer", 2))
        self.run_script(answer("Done."))
        self.assertIsNone(self.log[0]["budget"])

    def test_an_answer_that_uses_up_the_budget_is_still_an_answer(self):
        result = self.run_script(answer("Done."), budget=1)
        self.assertEqual(result.reason, "final_answer")

    def test_a_line_of_the_log_stays_one_line_for_every_reader(self):
        """Other tools use splitlines, which also splits at characters that JSON leaves alone."""
        text = "é one\x85two\u2028three\u2029four\r\n\v\f\x1c\x1d\x1efive"
        self.note.write_bytes(text.encode())
        self.run_script(calls(("read_file", {"path": "note.md"})), answer(text))
        self.assertEqual(self.results()[0]["content"], text)
        self.assertEqual(self.log[-2]["text"], text)

    def test_other_reasons_to_stop(self):
        self.assertEqual(self.run_script(answer("", "refusal")).reason, "refusal")
        self.assertEqual(self.run_script(KeyboardInterrupt()).reason, "interrupted")
        self.assertEqual(self.run_script(RuntimeError("no network")).reason, "error")
        self.assertEqual(self.log[-1]["error"], "RuntimeError: no network")


class WorkspaceTest(TempFolder):
    def test_paths_that_try_to_escape(self):
        secret = self.root / "secret.md"
        secret.write_text("secret")
        twin = self.root / "workspace-2"  # shares the start of its name
        twin.mkdir()
        (twin / "secret.md").write_text("secret")
        (self.workspace / "link.md").symlink_to(secret)
        (self.workspace / "folder").symlink_to(self.root)
        paths = ["../secret.md", str(secret), "link.md", "folder/secret.md"]
        paths += ["../workspace-2/secret.md", "folder/../secret.md"]

        reads = [("read_file", {"path": path}) for path in paths]
        edits = [
            ("edit_file", {"path": path, "old_text": "secret", "new_text": "x"}) for path in paths
        ]
        self.run_script(calls(*reads, *edits), answer())

        self.assertEqual(len(self.results()), 2 * len(paths))
        for line in self.results():
            self.assertFalse(line["ok"])
            self.assertIn("outside the workspace", line["content"])
        self.assertEqual(secret.read_text(), "secret")
        self.assertEqual((twin / "secret.md").read_text(), "secret")

    def test_a_symlink_that_stays_inside_works(self):
        (self.workspace / "link.md").symlink_to(self.note)
        self.run_script(calls(("read_file", {"path": "link.md"})), answer())
        self.assertTrue(self.results()[0]["ok"])

    def test_edit_keeps_line_endings(self):
        self.note.write_bytes(b"one\r\ntwo\r\n")
        edit = {"path": "note.md", "old_text": "two", "new_text": "three"}
        self.run_script(calls(("edit_file", edit)), answer())
        self.assertEqual(self.note.read_bytes(), b"one\r\nthree\r\n")


class AgentFileTest(TempFolder):
    def test_claude_code_file(self):
        agent = self.load(
            "---\nname: tidy\ndescription: Tidies text\ntools: Read, Edit, Bash, Write\n"
            "model: sonnet\nmaxTurns: 4\npermissionMode: plan\n---\n\nYou tidy text.\n"
        )
        self.assertEqual((agent.name, agent.prompt), ("tidy", "You tidy text."))
        self.assertEqual(agent.tools, BOTH)
        self.assertEqual(agent.unsupported, ["Bash", "Write"])
        self.assertEqual((agent.model, agent.max_turns), ("sonnet", 4))
        self.assertEqual(agent.ignored, ["permissionMode"])

    def test_copilot_file(self):
        agent = self.load(
            "---\ndescription: Tidies text\ntools: ['read', 'edit/editFiles', 'search', 'gh/*']\n"
            "model: ['GPT-5 (copilot)', 'other']\n---\nYou tidy text.\n",
            name="tidy.agent.md",
        )
        self.assertEqual((agent.name, agent.prompt), ("tidy", "You tidy text."))
        self.assertEqual(agent.tools, BOTH)
        self.assertEqual(agent.unsupported, ["search", "gh/*"])
        self.assertEqual(agent.model, "GPT-5 (copilot)")

    def tools_of(self, settings):
        agent = self.load(f"---\nname: a\n{settings}\n---\nHi")
        return agent.tools, agent.unsupported

    def test_never_more_tools_than_listed(self):
        self.assertEqual(self.tools_of("tools: Read"), (["read_file"], []))
        self.assertEqual(self.tools_of("tools: []"), ([], []))
        self.assertEqual(self.tools_of("description: no tools line"), ([], []))
        self.assertEqual(self.tools_of("tools: ['*']"), (BOTH, []))
        self.assertEqual(self.tools_of("tools: Read(a, Edit, b)"), ([], ["Read(a, Edit, b)"]))
        self.assertEqual(
            self.tools_of("tools: Read, Edit\ndisallowedTools: Edit(docs/**)"), (["read_file"], [])
        )
        self.assertFalse(self.load("---\nname: a\n---\nHi").lists_tools)

    def test_files_that_cannot_be_used(self):
        for text in ["No frontmatter", "---\ntools: [Read\n---\nHi", "---\nmaxTurns: 0\n---\nHi"]:
            with self.subTest(text), self.assertRaises(AgentFileError):
                self.load(text)

    def test_the_example_agent(self):
        agent = load_agent(BOOK / "agents" / "proofreader.md")
        self.assertEqual((agent.tools, agent.unsupported, agent.ignored), (BOTH, [], []))


class ClaudeTest(TempFolder):
    """The real SDK against made-up answers, with no connection."""

    KEY = "made-up-key"

    def run_claude(self, *answers, model=None):
        self.requests, answers = [], list(answers)

        def respond(request):
            self.requests.append(json.loads(request.content))
            status, body = answers.pop(0)
            return httpx2.Response(status, json=body)

        client = functools.partial(
            anthropic.Anthropic,
            http_client=anthropic.DefaultHttpxClient(transport=httpx2.MockTransport(respond)),
            max_retries=0,
        )
        log = Log(self.root / "logs")
        with (
            mock.patch("anthropic.Anthropic", client),
            mock.patch.dict(os.environ, {"ANTHROPIC_API_KEY": self.KEY}),
        ):
            result = run_agent(
                Agent("test", "Be helpful.", BOTH, model=model),
                "Read it.", self.workspace, homunculus.ask_claude, log,
            )
        self.log_text = log.path.read_text()
        return result

    @staticmethod
    def message(stop, *content):
        usage = {"input_tokens": 9, "output_tokens": 3, "cache_read_input_tokens": 2}
        return 200, {
            "id": "msg_1", "type": "message", "role": "assistant", "model": "claude-test",
            "content": list(content), "stop_reason": stop, "stop_sequence": None, "usage": usage,
        }

    def test_a_run_through_the_sdk(self):
        thinking = {"type": "thinking", "thinking": "", "signature": "signed"}
        use = {"type": "tool_use", "id": "t1", "name": "read_file", "input": {"path": "note.md"}}
        result = self.run_claude(
            self.message("tool_use", thinking, use),
            self.message("end_turn", {"type": "text", "text": "Read."}),
        )
        self.assertEqual((result.reason, result.text), ("final_answer", "Read."))
        self.assertEqual(
            result.tokens, {"input": 18, "output": 6, "cache_read": 4, "cache_write": 0}
        )
        first, second = self.requests
        self.assertEqual(first["model"], "claude-opus-5-6")
        self.assertEqual([tool["name"] for tool in first["tools"]], BOTH)
        returned = second["messages"][1]["content"]
        self.assertEqual(returned[0], thinking)
        self.assertEqual({key: returned[1][key] for key in use}, use)
        self.assertEqual(
            second["messages"][2]["content"],
            [{"type": "tool_result", "tool_use_id": "t1", "content": "The kettel is on.\n",
              "is_error": False}],
        )

    def test_model_names(self):
        done = self.message("end_turn", {"type": "text", "text": "Hi."})
        for given, sent in {
            "sonnet": "claude-sonnet-5-6", "claude-opus-5-5": "claude-opus-5-5",
            "inherit": "claude-opus-5-6", "GPT-5 (copilot)": "claude-opus-5-6",
        }.items():
            self.run_claude(done, model=given)
            self.assertEqual(self.requests[0]["model"], sent)

    def test_the_key_stays_out_of_the_log(self):
        body = {"type": "error", "error": {"type": "x", "message": f"bad key {self.KEY}"}}
        result = self.run_claude((401, body))
        self.assertEqual(result.reason, "error")
        self.assertIn("AuthenticationError", self.log_text)
        self.assertNotIn(self.KEY, self.log_text)


class CommandLineTest(TempFolder):
    FIELDS = {"format", "result", "reason", "text", "turns", "tokens", "model", "log", "problem"}

    def run_main(self, *arguments, script=()):
        output, errors = io.StringIO(), io.StringIO()
        with (contextlib.redirect_stdout(output), contextlib.redirect_stderr(errors),
              mock.patch.object(homunculus, "ask_claude", FakeModel(*script))):
            code = homunculus.main([str(argument) for argument in arguments])
        return code, output.getvalue(), errors.getvalue()

    def run_agent_file(self, *extra, script=()):
        return self.run_main(BOOK / "agents" / "proofreader.md", "Fix it.", "--workspace",
                             self.workspace, "--logs", self.root / "logs", *extra, script=script)

    def test_an_answer_is_printed_and_the_log_goes_where_it_is_told(self):
        code, output, errors = self.run_agent_file(script=[answer("All fixed.")])
        self.assertEqual((0, "All fixed.\n"), (code, output))
        log = next((self.root / "logs").iterdir())
        self.assertIn(f"Log: {log.resolve()}", errors)

    def test_the_json_result_says_the_same_as_the_exit_code(self):
        cases = [(0, "done", "final_answer", [answer("All fixed.")]),
                 (2, "not_done", "max_tokens", [answer("Half", stop="max_tokens")]),
                 (2, "not_done", "error", [RuntimeError("no connection")])]
        for code, result, reason, script in cases:
            with self.subTest(reason):
                found, output, _ = self.run_agent_file("--json", script=script)
                report = json.loads(output)
                self.assertEqual((code, result, reason),
                                 (found, report["result"], report["reason"]))
                self.assertEqual(self.FIELDS, set(report))
                self.assertEqual("homunculus-result-1", report["format"])
                self.assertTrue(Path(report["log"]).is_file())
                self.assertIsNone(report["problem"])

    def test_a_run_that_used_up_its_budget_is_not_done(self):
        read = calls(("read_file", {"path": "note.md"}))
        code, output, errors = self.run_agent_file("--json", "--budget", "15", script=[read, read])
        report = json.loads(output)
        self.assertEqual((2, "not_done", "budget", 1),
                         (code, report["result"], report["reason"], report["turns"]))
        self.assertEqual(self.FIELDS, set(report))
        code, output, errors = self.run_agent_file("--json", "--budget", "0")
        self.assertEqual((2, "problem"), (code, json.loads(output)["result"]))
        self.assertIn("--budget must be above 0", errors)

    def test_a_run_that_cannot_start_is_a_problem_in_the_result_too(self):
        for arguments in [("missing.md", "Fix it.", "--workspace", self.workspace),
                          (BOOK / "agents" / "proofreader.md", "Fix it.", "--workspace",
                           self.root / "nowhere"),
                          (BOOK / "agents" / "proofreader.md", "Fix it.", "--workspace",
                           self.workspace, "--logs", self.workspace / "logs")]:
            with self.subTest(arguments):
                code, output, errors = self.run_main(*arguments, "--json")
                report = json.loads(output)
                self.assertEqual((2, "problem"), (code, report["result"]))
                self.assertEqual(self.FIELDS, set(report))
                self.assertIn(report["problem"], errors)
                self.assertFalse((self.root / "logs").exists())


class HomeFolder(unittest.TestCase):
    def test_what_is_produced_is_kept_outside_the_repository(self):
        book = Path(homunculus.__file__).resolve().parent
        with mock.patch.dict(os.environ):
            os.environ.pop("HOMUNCULUS_HOME", None)
            usual = homunculus.home()
            os.environ["HOMUNCULUS_HOME"] = "~/elsewhere"
            other = homunculus.home()
        self.assertEqual(Path.home() / ".bibliotheca" / "homunculus", usual)
        self.assertEqual(Path.home() / "elsewhere", other)
        self.assertFalse(usual.resolve().is_relative_to(book), "a new clone would lose it")


class SharedAgentFiles(unittest.TestCase):
    """The same files, with the same expectations, are in every book that reads agent files."""

    FOLDER = Path(__file__).resolve().parent / "agent-files"
    EXPECTED = json.loads((FOLDER / "expected.json").read_text(encoding="utf-8"))

    def test_every_file_has_an_expectation(self):
        files = {path.name for path in self.FOLDER.iterdir()} - {"expected.json"}
        self.assertEqual(files, set(self.EXPECTED["files"]))

    def test_an_agent_never_gets_more_than_its_file_gives(self):
        for name, expected in self.EXPECTED["files"].items():
            with self.subTest(name):
                if not expected["reads"]:
                    with self.assertRaises((AgentFileError, UnicodeDecodeError)):
                        load_agent(self.FOLDER / name)
                    continue
                agent = load_agent(self.FOLDER / name)
                self.assertEqual(expected["tools"] is not None, agent.lists_tools)
                if "edit_file" in agent.tools:
                    self.assertTrue(expected["edit"], "it can edit, and its file does not say so")
                elif expected["edit"]:
                    # Homunculus supports less than Claude Code or Copilot. It must say so.
                    self.assertTrue(agent.unsupported or not agent.lists_tools)

    def test_the_names_of_the_tools_are_among_the_shared_ones(self):
        names = self.EXPECTED["names"]
        for name, tool in homunculus.TOOL_NAMES.items():
            with self.subTest(name):
                self.assertIn(name, names["edit" if tool == "edit_file" else "read"])
                self.assertNotIn(name, names["shell"])


if __name__ == "__main__":
    unittest.main()
