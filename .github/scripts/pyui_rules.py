"""Checks a PR against the rules in App/PyUI/AGENTS.md that can be checked mechanically.

usage: pyui_rules.py <base> <head>
       pyui_rules.py --list-rule3      print what rule 3 finds today, in allowlist form

Rules 1, 2 and 4 look at the lines the PR adds. Rule 3 looks at the whole tree at <head>:
every module-level function and every static or class method under App/PyUI must be on
.github/pyui-rule3-allowlist.txt, so a rename or a move cannot slip past. Rule 5 is not
checked: it needs judgement.
"""

import ast
import os
import re
import subprocess
import sys

PYUI = "App/PyUI/"
TESTS = "App/PyUI/tests/"
DEVICES = "App/PyUI/main-ui/devices/"
ENTRY_POINTS = {"App/PyUI/main-ui/mainui.py", "App/PyUI/main-ui/desktop.py"}
ALLOWLIST = ".github/pyui-rule3-allowlist.txt"

RULE_2_4 = re.compile(r"spruce/|Saves/spruce|PLATFORM_ARCHITECTURE|armhf|aarch64|platform\.machine|os\.uname")
RULE_1 = re.compile(r"[\"'](/(mnt|usr|bin|opt|media|userdata|root)/)")


class PyUiRules:
    def __init__(self):
        self.failed = False

    def git(self, *args):
        return subprocess.run(["git", *args], capture_output=True, encoding="utf-8", check=True).stdout

    def error(self, path, line, message):
        self.failed = True
        where = f"file={path},line={line}" if line else f"file={path}"
        print(f"::error {where}::{message}")

    def python_files(self, ref):
        return [p for p in self.git("ls-tree", "-r", "--name-only", ref, "--", PYUI).splitlines()
                if p.endswith(".py") and not p.startswith(TESTS)]

    def added_lines(self, base, head):
        """(path, line number, text) for each line the PR adds to a PyUI Python file."""
        diff = self.git("diff", "-U0", "--no-color", base, head, "--", f"{PYUI}*.py", f":!{TESTS}")
        path = line = None
        for row in diff.splitlines():
            if row.startswith("+++ "):
                path = row[6:] if row.startswith("+++ b/") else None
            elif row.startswith("@@"):
                line = int(re.search(r"\+(\d+)", row).group(1))
            elif path and row.startswith("+"):
                yield path, line, row[1:]
                line += 1

    def check_added_lines(self, base, head):
        for path, line, text in self.added_lines(base, head):
            if text.lstrip().startswith("#"):
                continue
            found = RULE_2_4.search(text)
            if found:
                self.error(path, line, f"AGENTS.md rules 2/4: no spruce paths or architecture checks in PyUI ({found.group(0)})")
            found = RULE_1.search(text)
            if found and not path.startswith(DEVICES):
                self.error(path, line, f"AGENTS.md rule 1: no hardcoded absolute paths outside devices/ ({found.group(1)})")

    def rule3_entries(self, ref):
        """{entry: line} for each module-level function and static/class method at ref."""
        entries = {}
        for path in self.python_files(ref):
            if path in ENTRY_POINTS:
                continue
            try:
                tree = ast.parse(self.git("show", f"{ref}:{path}"))
            except SyntaxError:
                continue  # pr-checks.sh reports it
            for node in tree.body:
                if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    entries[f"{path}::{node.name}"] = node.lineno
            for cls in (n for n in ast.walk(tree) if isinstance(n, ast.ClassDef)):
                for node in cls.body:
                    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                        kinds = {d.id for d in node.decorator_list if isinstance(d, ast.Name)}
                        if kinds & {"staticmethod", "classmethod"}:
                            entries[f"{path}::{cls.name}.{node.name}"] = node.lineno
        return entries

    def allowlist(self):
        with open(ALLOWLIST, encoding="utf-8") as f:
            return {l.strip() for l in f if l.strip() and not l.startswith("#")}

    def check_rule3(self, head):
        allowed = self.allowlist()
        for entry, line in sorted(self.rule3_entries(head).items()):
            if entry not in allowed:
                path, name = entry.split("::")
                self.error(path, line, f"AGENTS.md rule 3: {name} is a module-level function or a static/class method. "
                           "Make it an instance method; only a Device-style holder may be static, "
                           f"and only a maintainer adds one to {ALLOWLIST}.")

    def main(self, argv):
        if argv == ["--list-rule3"]:
            print("\n".join(sorted(self.rule3_entries("HEAD"))))
            return 0
        base, head = argv
        if not self.git("diff", "--name-only", base, head, "--", PYUI).strip():
            print("No PyUI changes.")
            return 0
        self.check_added_lines(base, head)
        self.check_rule3(head)
        if not self.failed:
            print("PyUI rules 1-4: OK")
        return 1 if self.failed else 0


if __name__ == "__main__":
    os.chdir(subprocess.run(["git", "rev-parse", "--show-toplevel"], capture_output=True, text=True, check=True).stdout.strip())
    sys.exit(PyUiRules().main(sys.argv[1:]))
