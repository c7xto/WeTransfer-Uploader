"""Runs against a local stand-in page. It never contacts WeTransfer."""
import contextlib
import io
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

TMP = tempfile.mkdtemp()
os.environ["WETRANSFER_PROFILE"] = str(Path(TMP) / "profile")

import wetransfer_upload as wt  # noqa: E402

MOCK = """<!doctype html><meta charset="utf-8">
<input type="file" multiple id="f"><input type="file" webkitdirectory id="d">
<ul id="list"></ul><ul id="folders"></ul><pre id="paths" hidden></pre>
<input placeholder="Title"><button id="go">%s</button><div id="out"></div>
<script>
f.onchange = () => list.innerHTML = [...f.files].map(x => '<li>' + x.name + '</li>').join('');
d.onchange = () => {
  const all = [...d.files], name = all[0].webkitRelativePath.split('/')[0];
  folders.innerHTML += '<li><div>' + name + '</div><div>Folder \u00b7 ' + all.length + ' item' + (all.length > 1 ? 's' : '') + '</div></li>';
  paths.textContent = all.map(x => x.webkitRelativePath).sort().join('|');
  document.title = paths.textContent;
};
go.onclick = () => out.textContent = "You're done! https://we.tl/t-DUMMY123";
</script>"""


class UploadTest(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp(dir=TMP))
        self.big = self.dir / "dummy drawing set.bin"
        with self.big.open("wb") as handle:
            handle.truncate(25 * 1_048_576)

    def run_tool(self, button, *options, extra=""):
        page = self.dir / "mock.html"
        page.write_text(MOCK % button + extra, encoding="utf-8")
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = wt.main(["--url", page.as_uri(), "upload", str(self.big), *options,
                            "--title", "Dummy"])
        return code, out.getvalue() + err.getvalue()

    def test_preview_never_requests_a_link(self):
        code, output = self.run_tool("Get a link")
        self.assertEqual(code, 0, output)
        self.assertIn("25.0 MB", output)
        self.assertNotIn("we.tl", output)

    def test_get_link_returns_the_link(self):
        code, output = self.run_tool("Get a link", "--get-link")
        self.assertEqual(code, 0, output)
        self.assertIn("https://we.tl/t-DUMMY123", output)

    def test_never_presses_a_send_button(self):
        code, output = self.run_tool("Transfer", "--get-link")
        self.assertEqual(code, 1, output)
        self.assertNotIn("we.tl", output)

    def test_switches_from_email_mode_to_link_mode(self):
        extra = ('<button data-testid="transfer-options-button">...</button>'
                 '<label onclick="go.textContent=`Get a link`">Create link</label>')
        code, output = self.run_tool("Transfer", "--get-link", extra=extra)
        self.assertEqual(code, 0, output)
        self.assertIn("https://we.tl/t-DUMMY123", output)

    def test_login_opens_a_plain_browser(self):
        with mock.patch.object(wt, "find_browser", return_value="browser"),                 mock.patch.object(wt.subprocess, "run") as run, contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(wt.main(["login"]), 0)
        command = run.call_args.args[0]
        self.assertEqual(command[0], "browser")
        self.assertFalse([a for a in command if a.startswith(("--no-sandbox", "--enable-automation", "--remote"))])

    def test_missing_file_is_refused(self):
        with self.assertRaises(wt.UploadError):
            wt.check_paths([str(self.dir / "nope.pdf")])

    def make_folder(self, *names):
        folder = self.dir / "Site Pack"
        for name in names:
            path = folder / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("dummy")
        return folder

    def test_folder_preview_with_loose_file(self):
        folder = self.make_folder("a.txt", "sub/b.txt", "sub/deeper/c.txt")
        code, output = self.run_tool("Get a link", str(folder))
        self.assertEqual(code, 0, output)
        self.assertIn("Folder: Site Pack  (3 files", output)
        self.assertNotIn("we.tl", output)

    def test_system_files_are_left_out_and_sub_folders_kept(self):
        folder = self.make_folder("a.txt", "sub/b.txt", "Thumbs.db", "sub/desktop.ini", "~$plan.xlsx")
        with tempfile.TemporaryDirectory() as staging, contextlib.redirect_stdout(io.StringIO()) as out:
            sent, count = wt.prepare_folder(folder, staging)
            inside = sorted(p.relative_to(sent).as_posix() for p in sent.rglob("*") if p.is_file())
        self.assertEqual((count, inside, sent.name), (2, ["a.txt", "sub/b.txt"], "Site Pack"))
        self.assertEqual(out.getvalue().count("Skipped system file"), 3)
        self.assertTrue((folder / "Thumbs.db").exists())  # the original is not touched

    def test_empty_file_inside_a_folder_is_refused(self):
        folder = self.make_folder("a.txt")
        (folder / "nothing.txt").touch()
        with self.assertRaises(wt.UploadError):
            wt.scan_folder(folder)


if __name__ == "__main__":
    unittest.main()
