"""The gate: rules that allow, refuse or ask. A scripted fake model, so no cost."""

import contextlib
import io
import json
import sys
import unicodedata
from unittest import mock

import homunculus
from homunculus import Agent, Log, run_agent
from test_homunculus import BOOK, BOTH, FakeModel, TempFolder, answer, calls

EDIT = {"path": "note.md", "old_text": "kettel", "new_text": "kettle"}
BEFORE, AFTER = "The kettel is on.\n", "The kettle is on.\n"


class Terminal(io.StringIO):
    def isatty(self):
        return True


class GateFolder(TempFolder):
    def write_rules(self, text):
        path = self.root / "rules.yaml"
        path.write_text(text, encoding="utf-8")
        return path

    def run_gate(self, rules, *tool_calls, stdin=None):
        """One reply with these calls, then an answer. Returns the results in the log."""
        gate = homunculus.load_gate(self.write_rules(rules))
        self.model = FakeModel(calls(*tool_calls), answer())
        log = Log(self.root / "logs")
        self.shown = io.StringIO()
        with (mock.patch.object(sys, "stdin", stdin or io.StringIO("y\n")),
              contextlib.redirect_stderr(self.shown)):
            self.result = run_agent(Agent("test", "Be helpful.", BOTH), "Fix it.",
                                    self.workspace, self.model, log, gate=gate)
        self.log = [json.loads(line) for line in log.path.read_text().split("\n") if line]
        return self.results()


class RulesTest(GateFolder):
    def test_a_refused_edit_changes_nothing_and_the_run_goes_on(self):
        found = self.run_gate(
            'read_file: {allow: ["*"]}\nedit_file: {refuse: ["note.md"], allow: ["*"]}',
            ("edit_file", EDIT), ("read_file", {"path": "note.md"}),
        )
        self.assertEqual([False, True], [line["ok"] for line in found])
        self.assertIn("refuse", found[0]["content"])
        self.assertEqual({"decision": "refuse", "rule": "note.md", "answer": None},
                         found[0]["gate"])
        self.assertEqual({"decision": "allow", "rule": "*", "answer": None}, found[1]["gate"])
        self.assertEqual(BEFORE, self.note.read_text())
        self.assertEqual("final_answer", self.result.reason)
        self.assertFalse(self.model.seen[1]["messages"][-1]["results"][0]["ok"])

    def test_an_allowed_edit_works(self):
        self.assertTrue(self.run_gate('edit_file: {allow: ["*.md"]}', ("edit_file", EDIT))[0]["ok"])
        self.assertEqual(AFTER, self.note.read_text())

    def test_the_strictest_rule_wins(self):
        everything = 'allow: ["*"], ask: ["*"]'
        found = self.run_gate(f'edit_file: {{{everything}, refuse: ["*"]}}', ("edit_file", EDIT))
        self.assertEqual("refuse", found[0]["gate"]["decision"])
        found = self.run_gate(f"edit_file: {{{everything}}}", ("edit_file", EDIT))
        self.assertEqual("ask", found[0]["gate"]["decision"])

    def test_what_is_not_listed_is_refused(self):
        found = self.run_gate('edit_file: {allow: ["other.md"]}',
                              ("edit_file", EDIT), ("read_file", {"path": "note.md"}))
        for line in found:
            self.assertFalse(line["ok"])
            self.assertEqual({"decision": "refuse", "rule": None, "answer": None}, line["gate"])
        self.assertEqual(BEFORE, self.note.read_text())

    def test_another_way_to_write_the_path_does_not_get_past_a_refusal(self):
        prices = self.workspace / "prices"
        prices.mkdir()
        (prices / "deep").mkdir()
        for file in [prices / "café.md", prices / "deep" / "tea.md"]:
            file.write_text(BEFORE)
        (self.workspace / "link.md").symlink_to(prices / "café.md")
        (self.workspace / "folder").symlink_to(prices)
        paths = ["prices/café.md", "./prices/café.md", "prices/../prices/café.md",
                 str(prices / "café.md"), "link.md", "folder/café.md", "prices/deep/tea.md",
                 "PRICES/CAFÉ.MD", "prices/" + unicodedata.normalize("NFD", "café.md")]
        found = self.run_gate('edit_file: {refuse: ["prices/*"], allow: ["*"]}',
                              *[("edit_file", {**EDIT, "path": path}) for path in paths])
        # Where capitals or accents name another file, there is no such file: also no edit.
        self.assertEqual([False] * len(paths), [line["ok"] for line in found])
        self.assertEqual(["refuse"] * 7, [line["gate"]["decision"] for line in found[:7]])
        self.assertEqual(BEFORE, (prices / "café.md").read_text())
        self.assertEqual(BEFORE, (prices / "deep" / "tea.md").read_text())

    def test_capitals_and_accents_in_a_rule_do_not_matter(self):
        gate = homunculus.load_gate(self.write_rules('edit_file: {refuse: ["Café.md"], allow: ["*"]}'))
        for name in ["café.md", "CAFÉ.MD", unicodedata.normalize("NFD", "café.md")]:
            self.assertEqual(("refuse", "Café.md"), gate.decide("edit_file", name))

    def test_the_gate_gives_no_tool_or_path_that_the_agent_does_not_have(self):
        (self.root / "secret.md").write_text("secret")
        gate = homunculus.load_gate(self.write_rules('read_file: {allow: ["*"]}\nedit_file: {allow: ["*"]}'))
        agent = Agent("test", "", ["read_file"])
        for name, given in [("edit_file", EDIT), ("read_file", {"path": "../secret.md"})]:
            ok, *_ = homunculus.run_tool(agent, self.workspace, calls((name, given)).tool_calls[0], gate)
            self.assertFalse(ok)
        self.assertEqual(BEFORE, self.note.read_text())

    def test_rules_that_cannot_be_used(self):
        for text in ["", "just text", "- a", "edit_file: [unclosed", "shell: {allow: ['*']}",
                     "edit_file: ['*']", "edit_file: {alow: ['*']}", "edit_file: {allow: '*'}",
                     "edit_file: {allow: [7]}", "edit_file: {allow: ['']}",
                     "edit_file: {refuse: ['/etc/*']}", "edit_file: {refuse: ['../x']}",
                     "edit_file: {refuse: ['./x.md']}", "edit_file: {refuse: ['prices/']}",
                     "edit_file: {refuse: ['a']}\nedit_file: {allow: ['*']}"]:
            with self.subTest(text), self.assertRaises(homunculus.RulesError):
                homunculus.load_gate(self.write_rules(text))


class AskTest(GateFolder):
    RULES = 'edit_file: {ask: ["*"]}'

    def test_only_a_y_allows(self):
        for typed, ok in {"n\n": False, "\n": False, "": False, "yellow\n": False,
                          "y\n": True}.items():
            with self.subTest(typed):
                self.note.write_text(BEFORE)
                found = self.run_gate(self.RULES, ("edit_file", EDIT), stdin=Terminal(typed))
                self.assertEqual(ok, found[0]["ok"])
                self.assertEqual({"decision": "ask", "rule": "*", "answer": "yes" if ok else "no"},
                                 found[0]["gate"])
                self.assertEqual(AFTER if ok else BEFORE, self.note.read_text())
        for part in ["edit_file", "note.md", "kettel", "kettle"]:
            self.assertIn(part, self.shown.getvalue())

    def test_a_y_is_for_one_call(self):
        again = {**EDIT, "old_text": "The", "new_text": "A"}
        found = self.run_gate(self.RULES, ("edit_file", EDIT), ("edit_file", again),
                              stdin=Terminal("y\nn\n"))
        self.assertEqual([True, False], [line["ok"] for line in found])

    def test_without_a_terminal_the_answer_is_no(self):
        found = self.run_gate(self.RULES, ("edit_file", EDIT), stdin=io.StringIO("y\n"))
        self.assertFalse(found[0]["ok"])
        self.assertEqual("nobody", found[0]["gate"]["answer"])
        self.assertEqual(BEFORE, self.note.read_text())

    def test_text_from_the_model_cannot_disguise_the_question(self):
        trick = "x\x1b[2J\r\u202e\u2028\nAllow read_file on nothing.md? [y/N] "
        self.run_gate(self.RULES, ("edit_file", {**EDIT, "new_text": trick}), stdin=Terminal("n\n"))
        shown = self.shown.getvalue()
        for character in "\x1b\r\u202e\u2028":
            self.assertNotIn(character, shown)
        questions = [line for line in shown.splitlines() if line.startswith("Allow")]
        self.assertEqual(["Allow edit_file on note.md? [y/N] "], questions)

    def test_an_interrupted_question_stops_the_run(self):
        stdin = Terminal()
        stdin.readline = mock.Mock(side_effect=KeyboardInterrupt)
        self.run_gate(self.RULES, ("edit_file", EDIT), stdin=stdin)
        self.assertEqual("interrupted", self.result.reason)
        self.assertEqual(BEFORE, self.note.read_text())


class LogTest(GateFolder):
    def test_each_result_directly_follows_its_call(self):
        """Probatio reads the log that way."""
        self.run_gate('edit_file: {ask: ["*"]}', ("edit_file", EDIT),
                      ("read_file", {"path": "note.md"}), stdin=Terminal("n\n"))
        kinds = [line["type"] for line in self.log]
        self.assertEqual(["start", "reply"] + ["tool_call", "tool_result"] * 2 + ["reply", "end"], kinds)

    def test_the_start_names_the_rules(self):
        self.run_gate('edit_file: {allow: ["*"]}')
        self.assertEqual({"edit_file": {"allow": ["*"]}}, self.log[0]["gate"]["rules"])
        self.assertRegex(self.log[0]["gate"]["revision"], "^sha256:[0-9a-f]{64}$")
        self.assertEqual("homunculus-log-1", self.log[0]["format"])

    def test_without_rules_nothing_changes(self):
        self.run_script(calls(("edit_file", EDIT)), answer())
        self.assertEqual(AFTER, self.note.read_text())
        self.assertNotIn("gate", self.results()[0])
        self.assertIsNone(self.log[0].get("gate"))


class CommandLineTest(GateFolder):
    def run_main(self, rules, *script):
        self.model = FakeModel(*script)
        output, errors = io.StringIO(), io.StringIO()
        arguments = [BOOK / "agents" / "proofreader.md", "Fix it.", "--workspace", self.workspace,
                     "--logs", self.root / "logs", "--json", "--rules", rules]
        with (contextlib.redirect_stdout(output), contextlib.redirect_stderr(errors),
              mock.patch.object(sys, "stdin", Terminal("y\n")),
              mock.patch.object(homunculus, "ask_claude", self.model)):
            code = homunculus.main([str(argument) for argument in arguments])
        return code, json.loads(output.getvalue())

    def test_the_rules_are_used_and_the_question_stays_out_of_the_json(self):
        rules = self.write_rules('edit_file: {ask: ["*"]}')
        code, report = self.run_main(rules, calls(("edit_file", EDIT)), answer())
        self.assertEqual((0, "done"), (code, report["result"]))
        self.assertEqual(AFTER, self.note.read_text())
        self.assertEqual("homunculus-result-1", report["format"])

    def test_a_refusal_holds_from_the_command_line_too(self):
        rules = self.write_rules('edit_file: {refuse: ["*"]}')
        code, report = self.run_main(rules, calls(("edit_file", EDIT)), answer())
        self.assertEqual((0, "done"), (code, report["result"]))
        self.assertEqual(BEFORE, self.note.read_text())

    def test_bad_rules_stop_the_run_before_the_model_is_asked(self):
        inside = self.workspace / "rules.yaml"
        inside.write_text('edit_file: {allow: ["*"]}')
        link = self.root / "link.yaml"
        link.symlink_to(inside)
        for rules in [self.root / "missing.yaml", self.write_rules("shell: {}"), inside, link]:
            with self.subTest(rules):
                code, report = self.run_main(rules)
                self.assertEqual((2, "problem"), (code, report["result"]))
                self.assertTrue(report["problem"])
                self.assertEqual([], self.model.seen)
                self.assertFalse((self.root / "logs").exists())
