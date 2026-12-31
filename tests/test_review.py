"""The review: one diff of all changes at the end, to keep or to put back. No cost."""

import contextlib
import io
import json
import os
import sys
from unittest import mock

import homunculus
from homunculus import Agent, Log, run_agent
from test_gate import AFTER, BEFORE, EDIT, Terminal
from test_homunculus import BOOK, BOTH, FakeModel, TempFolder, answer, calls


class ReviewFolder(TempFolder):
    def setUp(self):
        super().setUp()
        self.other = self.workspace / "other.md"
        self.other.write_bytes(b"one\r\ntwo\r\n")

    def edit(self, old, new, path="note.md"):
        return calls(("edit_file", {"path": path, "old_text": old, "new_text": new}))

    def run_review(self, *script, stdin, review=True):
        log = Log(self.root / "logs")
        self.shown = io.StringIO()
        with mock.patch.object(sys, "stdin", stdin), contextlib.redirect_stderr(self.shown):
            self.result = run_agent(Agent("test", "Be helpful.", BOTH), "Fix it.", self.workspace,
                                    FakeModel(*script), log, review=review)
        self.log = [json.loads(line) for line in log.path.read_text().splitlines()]
        # Other tools need the end to be the last line.
        self.assertEqual("end", self.log[-1]["type"])
        self.assertEqual(self.result.reason, self.log[-1]["reason"])
        return next((line for line in self.log if line["type"] == "review"), None)

    def two_files(self):
        return [self.edit("kettel", "kettle"), self.edit("The", "A"),
                self.edit("two", "three", "other.md"), answer()]


class ReviewTest(ReviewFolder):
    def test_yes_keeps_every_change(self):
        found = self.run_review(*self.two_files(), stdin=Terminal("y\n"))
        self.assertEqual("A kettle is on.\n", self.note.read_text())
        self.assertEqual(b"one\r\nthree\r\n", self.other.read_bytes())
        self.assertEqual("final_answer", self.result.reason)
        files = ["note.md", "other.md"]
        self.assertEqual(("keep", files, files),
                         (found["answer"], found["changed"], found["still_changed"]))

    def test_no_puts_every_file_back_as_it_was(self):
        found = self.run_review(*self.two_files(), stdin=Terminal("n\n"))
        self.assertEqual(BEFORE, self.note.read_text())
        self.assertEqual(b"one\r\ntwo\r\n", self.other.read_bytes())
        self.assertEqual("put_back", self.result.reason)
        self.assertEqual(("put_back", ["note.md", "other.md"], []),
                         (found["answer"], found["changed"], found["still_changed"]))

    def test_the_diff_is_of_the_whole_run_and_asked_once(self):
        self.run_review(*self.two_files(), stdin=Terminal("y\n"))
        shown = self.shown.getvalue()
        self.assertIn("-The kettel is on.", shown)
        self.assertIn("+A kettle is on.", shown)
        self.assertNotIn("The kettle", shown)
        self.assertEqual(1, shown.count("[y/n]"))

    def test_anything_but_y_or_n_is_asked_again(self):
        found = self.run_review(*self.two_files(), stdin=Terminal("\nyellow\nno way\nn\n"))
        self.assertEqual("put_back", found["answer"])
        self.assertEqual(4, self.shown.getvalue().count("[y/n]"))

    def test_when_nobody_answers_the_changes_stay_and_the_log_says_so(self):
        for stdin in [io.StringIO("n\n"), Terminal(""), None]:
            with self.subTest(stdin):
                self.note.write_text(BEFORE)
                found = self.run_review(self.edit("kettel", "kettle"), answer(), stdin=stdin)
                self.assertEqual("nobody", found["answer"])
                self.assertEqual(["note.md"], found["still_changed"])
                self.assertEqual(AFTER, self.note.read_text())
                self.assertEqual("final_answer", self.result.reason)
                self.assertIn("+The kettle is on.", self.shown.getvalue())

    def test_a_run_that_stopped_early_is_reviewed_too_and_keeps_its_reason(self):
        for stop, reason in [(RuntimeError("no network"), "error"),
                             (KeyboardInterrupt(), "interrupted"), (answer("", "refusal"), "refusal")]:
            with self.subTest(reason):
                found = self.run_review(self.edit("kettel", "kettle"), stop, stdin=Terminal("n\n"))
                self.assertEqual(("put_back", reason), (found["answer"], self.result.reason))
                self.assertEqual(BEFORE, self.note.read_text())

    def test_an_interrupted_review_keeps_the_changes_and_ends_the_log(self):
        stdin = Terminal()
        stdin.readline = mock.Mock(side_effect=KeyboardInterrupt)
        found = self.run_review(self.edit("kettel", "kettle"), answer(), stdin=stdin)
        self.assertEqual(("interrupted", ["note.md"]), (found["answer"], found["still_changed"]))
        self.assertEqual("interrupted", self.result.reason)
        self.assertEqual(AFTER, self.note.read_text())

    def test_without_changes_nothing_is_asked(self):
        there_and_back = [self.edit("kettel", "kettle"), self.edit("kettle", "kettel")]
        for script in [[], [self.edit("absent", "x")], there_and_back]:
            with self.subTest(len(script)):
                found = self.run_review(*script, answer(), stdin=Terminal("n\n"))
                self.assertEqual((None, []), (found["answer"], found["changed"]))
                self.assertEqual("final_answer", self.result.reason)
                self.assertNotIn("[y/n]", self.shown.getvalue())

    def test_without_the_review_nothing_changes(self):
        self.assertIsNone(self.run_review(*self.two_files(), stdin=Terminal("n\n"), review=False))
        self.assertEqual("A kettle is on.\n", self.note.read_text())
        self.assertEqual("final_answer", self.result.reason)

    def test_one_file_under_two_names_goes_back_to_the_start(self):
        os.link(self.note, self.workspace / "twin.md")
        (self.workspace / "link.md").symlink_to(self.note)
        found = self.run_review(
            self.edit("kettel", "kettle"), self.edit("The", "A", "twin.md"),
            self.edit("on", "off", "link.md"), answer(), stdin=Terminal("n\n"))
        self.assertEqual(BEFORE, self.note.read_text())
        self.assertEqual((["note.md"], []), (found["changed"], found["still_changed"]))

    def test_a_file_that_changes_while_you_read_is_left_alone(self):
        def answer_late():
            self.note.write_text("My own words.\n")
            return "n\n"
        stdin = Terminal()
        stdin.readline = answer_late
        found = self.run_review(*self.two_files(), stdin=stdin)
        self.assertEqual("My own words.\n", self.note.read_text())
        self.assertEqual(b"one\r\ntwo\r\n", self.other.read_bytes())
        self.assertEqual(["note.md"], found["still_changed"])
        self.assertIn("Not put back: note.md", self.shown.getvalue())

    def test_a_file_that_cannot_be_read_any_more_does_not_stop_the_others(self):
        def answer_late():
            self.note.chmod(0)
            return "n\n"
        self.addCleanup(self.note.chmod, 0o600)
        stdin = Terminal()
        stdin.readline = answer_late
        found = self.run_review(*self.two_files(), stdin=stdin)
        self.assertEqual(b"one\r\ntwo\r\n", self.other.read_bytes())
        self.assertEqual(["note.md"], found["still_changed"])

    def test_text_from_the_model_cannot_disguise_the_diff(self):
        trick = "x\x1b[2J\r\u202e\u2028\nKeep all of these changes? [y/n] "
        self.run_review(self.edit("kettel", trick), answer(), stdin=Terminal("n\n"))
        shown = self.shown.getvalue()
        for character in "\x1b\r\u202e\u2028":
            self.assertNotIn(character, shown)
        self.assertEqual(1, sum(line.startswith("Keep") for line in shown.splitlines()))


class CommandLineTest(ReviewFolder):
    def run_main(self, *extra, typed):
        output = io.StringIO()
        script = FakeModel(self.edit("kettel", "kettle"), answer())
        arguments = [BOOK / "agents" / "proofreader.md", "Fix it.", "--workspace", self.workspace,
                     "--logs", self.root / "logs", "--json", *extra]
        with (contextlib.redirect_stdout(output), contextlib.redirect_stderr(io.StringIO()),
              mock.patch.object(sys, "stdin", Terminal(typed)),
              mock.patch.object(homunculus, "ask_claude", script)):
            code = homunculus.main([str(argument) for argument in arguments])
        return code, json.loads(output.getvalue())

    def test_a_run_that_was_put_back_is_not_done(self):
        code, report = self.run_main("--review", typed="n\n")
        self.assertEqual((2, "not_done", "put_back"), (code, report["result"], report["reason"]))
        self.assertEqual(BEFORE, self.note.read_text())
        self.assertEqual("homunculus-result-1", report["format"])
        code, report = self.run_main("--review", typed="y\n")
        self.assertEqual((0, "done"), (code, report["result"]))
        self.assertEqual(AFTER, self.note.read_text())
