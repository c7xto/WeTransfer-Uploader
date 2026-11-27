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
<input type="file" multiple id="f"><ul id="list"></ul>
<input placeholder="Title"><button id="go">%s</button><div id="out"></div>
<script>
f.onchange = () => list.innerHTML = [...f.files].map(x => '<li>' + x.name + '</li>').join('');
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
            code = wt.main(["--url", page.as_uri(), "upload", str(self.big),
                            "--title", "Dummy", *options])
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
            wt.check_files([str(self.dir / "nope.pdf")])


if __name__ == "__main__":
    unittest.main()
