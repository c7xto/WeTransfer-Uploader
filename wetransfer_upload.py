#!/usr/bin/env python3
"""Upload files to WeTransfer by driving your own signed-in browser window.

Unofficial tool, not affiliated with WeTransfer.

  login    open a window so you can sign in (the session is kept in a local profile)
  upload   attach files and set a title; nothing is sent unless --get-link is given
  inspect  list the page's controls, to fix selectors when the site changes
"""
import argparse
import os
import re
import subprocess
import sys
import time
from pathlib import Path

SITE = "https://wetransfer.com/"
PROFILE = Path(os.environ.get("WETRANSFER_PROFILE", Path.home() / ".wetransfer-uploader" / "profile"))

# Only link-creating buttons. "Transfer" / "Send" are left out on purpose: they can email people.
LINK_BUTTON = re.compile(r"^\s*(get a link|get link|create link)\s*$", re.I)
LINK_RE = re.compile(r"https://(?:we\.tl/[\w-]+|wetransfer\.com/downloads/[\w/-]+)")
TITLE_FIELD = re.compile(r"title", re.I)
# Shown only once the upload has finished. A link seen before this is not trusted.
DONE_RE = re.compile(r"you.re done", re.I)

BROWSER_PATHS = [
    r"%ProgramFiles%\Google\Chrome\Application\chrome.exe",
    r"%LocalAppData%\Google\Chrome\Application\chrome.exe",
    r"%ProgramFiles%\BraveSoftware\Brave-Browser\Application\brave.exe",
    r"%ProgramFiles(x86)%\Microsoft\Edge\Application\msedge.exe",
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    "/Applications/Brave Browser.app/Contents/MacOS/Brave Browser",
    "/usr/bin/google-chrome",
    "/usr/bin/brave-browser",
    "/usr/bin/chromium",
]

CONTROLS_JS = """() => Array.from(document.querySelectorAll('input,textarea,button,[role=button]')).map(e =>
  [e.tagName, e.type || '', e.name || '', e.id || '', e.getAttribute('data-testid') || '',
   (e.getAttribute('aria-label') || e.placeholder || e.innerText || '').trim().slice(0, 40)].join(' | '))"""


class UploadError(Exception):
    pass


def find_browser(explicit=None):
    """Return a Chromium-based browser path, or None to use Playwright's own Chromium."""
    explicit = explicit or os.environ.get("WETRANSFER_BROWSER")
    if explicit:
        if not Path(explicit).is_file():
            raise UploadError(f"Browser not found: {explicit}")
        return explicit
    for candidate in BROWSER_PATHS:
        path = os.path.expandvars(candidate)
        if Path(path).is_file():
            return path
    return None


def check_files(paths):
    files = [Path(p).resolve() for p in paths]
    for f in files:
        if not f.is_file():
            raise UploadError(f"File not found: {f}")
        if f.stat().st_size == 0:
            raise UploadError(f"File is empty: {f}")
    names = [f.name for f in files]
    if len(set(names)) != len(names):
        raise UploadError("Two files have the same name.")
    return files


def open_context(playwright, args, headless):
    PROFILE.mkdir(parents=True, exist_ok=True)
    try:
        return playwright.chromium.launch_persistent_context(
        str(PROFILE), executable_path=find_browser(args.browser), headless=headless, no_viewport=True,
        chromium_sandbox=True,
            args=["--window-size=1400,1000"],  # hidden windows default to a cramped size
    )
    except Exception as error:
        if "existing browser session" in str(error) or "already in use" in str(error):
            raise UploadError("Close the tool's browser window first (its profile is in use).")
        raise


def fresh_page(context):
    """One tab only: close anything the browser restored from last time."""
    page = context.new_page()
    for other in context.pages:
        if other != page:
            other.close()
    return page


def run_login(args):
    """Open an ordinary, non-automated browser window on the tool's own profile."""
    browser = find_browser(args.browser)
    if not browser:
        raise UploadError("Sign-in needs Chrome, Brave or Edge. Install one or pass --browser.")
    PROFILE.mkdir(parents=True, exist_ok=True)
    print("Sign in in the window that opened, then close the window.")
    subprocess.run([browser, f"--user-data-dir={PROFILE}", "--no-first-run", args.url], check=False)
    print("Window closed. Check the sign-in with: upload <file> (preview).")


def page_links(page):
    values = page.evaluate("() => Array.from(document.querySelectorAll('input,textarea,a'))"
                           ".map(e => e.value || e.href || '').join(' ')")
    return set(LINK_RE.findall(page.inner_text("body") + " " + values))


def attach(page, files, title, timeout):
    file_input = page.locator("input[type=file]:not([webkitdirectory])").first
    try:
        file_input.wait_for(state="attached", timeout=timeout * 1000)
    except Exception:
        raise UploadError("No file field found. Run 'login' first, or 'inspect' if the site changed.")
    file_input.set_input_files([str(f) for f in files])
    page.wait_for_timeout(2000)
    shown = page.inner_text("body")
    missing = [f.name for f in files if f.name not in shown]
    if missing:
        raise UploadError(f"The page does not show these file names in full: {missing}")
    if title:
        field = page.get_by_placeholder(TITLE_FIELD).or_(page.get_by_label(TITLE_FIELD)).first
        try:
            field.fill(title, timeout=10000)
        except Exception:
            raise UploadError("Title field not found. Run 'inspect' to see the page's controls.")


def ensure_link_mode(page):
    """Switch the form from 'Send email' to 'Create link' if it is not already there."""
    link_button = page.get_by_role("button", name=LINK_BUTTON)
    if link_button.count():
        return
    options = page.get_by_test_id("transfer-options-button")
    try:
        options.click(timeout=10000)
        page.get_by_text("Create link", exact=True).click(timeout=10000)
        link_button.wait_for(timeout=10000)
        options.click(timeout=10000)
    except Exception:
        raise UploadError("Could not switch to link mode. Run 'inspect' to see the page's controls.")


def get_link(page, wait_minutes):
    button = page.get_by_role("button", name=LINK_BUTTON)
    if button.count() != 1:
        raise UploadError("Could not find exactly one 'Get a link' button. Is the page in link mode?")
    before = page_links(page)
    button.click()
    deadline = time.monotonic() + wait_minutes * 60
    while time.monotonic() < deadline:
        new = page_links(page) - before
        if new and DONE_RE.search(page.inner_text("body")):
            return sorted(new)[0]
        page.wait_for_timeout(1000)
    raise UploadError("No link appeared in time. Check your transfers on the site before retrying.")


def run_upload(args):
    from playwright.sync_api import sync_playwright

    files = check_files(args.files)
    for f in files:
        print(f"File: {f.name}  ({f.stat().st_size / 1_048_576:.1f} MB)")
    with sync_playwright() as p:
        context = open_context(p, args, headless=not args.show)
        try:
            page = fresh_page(context)
            page.goto(args.url, timeout=90000)
            try:
                attach(page, files, args.title, args.page_timeout)
                ensure_link_mode(page)
                if args.get_link:
                    print("Uploading. Keep this command running.", flush=True)
                    print("Link:", get_link(page, args.wait_minutes))
                else:
                    print("Preview only: files attached, no link requested.")
            finally:
                if args.screenshot:
                    page.screenshot(path=args.screenshot)
                    print("Screenshot:", args.screenshot)
        finally:
            context.close()


def run_inspect(args):
    from playwright.sync_api import sync_playwright

    with sync_playwright() as p:
        context = open_context(p, args, headless=not args.show)
        try:
            page = fresh_page(context)
            page.goto(args.url, timeout=90000)
            page.wait_for_timeout(8000)
            for line in page.evaluate(CONTROLS_JS):
                print(line)
        finally:
            context.close()


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--browser", help="path to a Chromium-based browser (or env WETRANSFER_BROWSER)")
    parser.add_argument("--url", default=SITE, help=argparse.SUPPRESS)
    parser.add_argument("--show", action="store_true", help="show the browser window (uploads run hidden)")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("login")
    sub.add_parser("inspect")
    up = sub.add_parser("upload")
    up.add_argument("files", nargs="+")
    up.add_argument("--title")
    up.add_argument("--get-link", action="store_true", help="press 'Get a link' (this uploads the files)")
    up.add_argument("--screenshot", help="save a picture of the final page")
    up.add_argument("--page-timeout", type=int, default=30, help="seconds to wait for the upload form")
    up.add_argument("--wait-minutes", type=int, default=60, help="how long to wait for the link")
    args = parser.parse_args(argv)
    try:
        {"login": run_login, "inspect": run_inspect, "upload": run_upload}[args.command](args)
    except UploadError as error:
        print("Error:", error, file=sys.stderr)
        return 1
    except ImportError:
        print("Error: Playwright is missing. Run: pip install -r requirements.txt", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
