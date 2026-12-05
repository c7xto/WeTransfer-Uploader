#!/usr/bin/env python3
"""Upload files and folders to WeTransfer by driving your own signed-in browser window.

Unofficial tool, not affiliated with WeTransfer.

  login    open a window so you can sign in (the session is kept in a local profile)
  upload   attach files or folders and set a title; nothing is sent unless --get-link is given
  delete   delete your own transfers by their we.tl links; preview unless --yes is given
  inspect  list the page's controls, to fix selectors when the site changes
"""
import argparse
import os
import re
import shutil
import subprocess
import sys
import tempfile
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

# Clutter that Windows, macOS and Office leave inside folders. Skipped inside folders only.
SYSTEM_FILES = {"thumbs.db", "ehthumbs.db", "desktop.ini", ".ds_store"}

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


def is_system_file(path):
    return path.name.lower() in SYSTEM_FILES or path.name.startswith("~$")


def scan_folder(folder):
    """Return (files to send, system files to leave out) for a folder and its sub-folders."""
    keep, skipped = [], []
    for root, _, names in os.walk(folder):
        for name in sorted(names):
            path = Path(root) / name
            (skipped if is_system_file(path) else keep).append(path)
    if not keep:
        raise UploadError(f"Folder has no files to upload: {folder}")
    empty = [str(p.relative_to(folder)) for p in keep if p.stat().st_size == 0]
    if empty:
        raise UploadError(f"Empty files in {folder.name}: {empty}")
    return keep, skipped


def check_paths(paths):
    """Split the arguments into loose files and folders, and refuse anything unusable."""
    files, folders = [], []
    for item in (Path(p).resolve() for p in paths):
        if item.is_dir():
            if not item.name:
                raise UploadError(f"Choose a folder, not a whole drive: {item}")
            folders.append(item)
        elif not item.is_file():
            raise UploadError(f"File not found: {item}")
        elif item.stat().st_size == 0:
            raise UploadError(f"File is empty: {item}")
        else:
            files.append(item)
    names = [p.name for p in files + folders]
    if len(set(names)) != len(names):
        raise UploadError("Two files or folders have the same name.")
    return files, folders


def prepare_folder(folder, staging):
    """Report a folder. If it holds system files, copy it without them and send the copy."""
    keep, skipped = scan_folder(folder)
    size = sum(p.stat().st_size for p in keep)
    count = f"{len(keep)} file" + ("" if len(keep) == 1 else "s")
    print(f"Folder: {folder.name}  ({count}, {size / 1_048_576:.1f} MB)")
    if not skipped:
        return folder, len(keep)
    for path in skipped:
        print(f"  Skipped system file: {path.relative_to(folder)}")
    copy = Path(staging) / folder.name
    for path in keep:
        target = copy / path.relative_to(folder)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, target)
    return copy, len(keep)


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


def file_field(page, selector, timeout, what):
    field = page.locator(selector).first
    try:
        field.wait_for(state="attached", timeout=timeout * 1000)
    except Exception:
        raise UploadError(f"No {what} field found. Run 'login' first, or 'inspect' if the site changed.")
    return field


def not_shown(page, files, folders):
    """Names the page does not list. A folder must appear with its exact number of items."""
    shown = page.inner_text("body")
    missing = [f.name for f in files if f.name not in shown]
    for folder, count in folders:
        number = f"(?:{count}|{count:,})"  # the page may write 1000 as 1,000
        pattern = re.escape(folder.name) + r"\W+Folder\W+" + number + r"\s+items?\b"
        if not re.search(pattern, shown):
            missing.append(f"{folder.name} (folder with {count} items)")
    return missing


def attach(page, files, folders, title, timeout):
    for folder, _ in folders:
        file_field(page, "input[type=file][webkitdirectory]", timeout, "folder").set_input_files(str(folder))
        page.wait_for_timeout(2000)
    if files:
        file_field(page, "input[type=file]:not([webkitdirectory])", timeout, "file").set_input_files(
            [str(f) for f in files])
    deadline = time.monotonic() + timeout
    page.wait_for_timeout(2000)
    missing = not_shown(page, files, folders)
    while missing and time.monotonic() < deadline:
        page.wait_for_timeout(1000)
        missing = not_shown(page, files, folders)
    if missing:
        raise UploadError(f"The page does not show these in full: {missing}")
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

    files, folders = check_paths(args.files)
    for f in files:
        print(f"File: {f.name}  ({f.stat().st_size / 1_048_576:.1f} MB)")
    # The staging copies must stay on disk until the upload has finished.
    with tempfile.TemporaryDirectory(prefix="wt-") as staging, sync_playwright() as p:
        folders = [prepare_folder(folder, Path(staging) / str(i)) for i, folder in enumerate(folders)]
        context = open_context(p, args, headless=not args.show)
        try:
            page = fresh_page(context)
            page.goto(args.url, timeout=90000)
            try:
                attach(page, files, folders, args.title, args.page_timeout)
                ensure_link_mode(page)
                if folders:  # filling the title scrolls the list; show the folders again for the picture
                    page.get_by_text(folders[0][0].name, exact=True).first.scroll_into_view_if_needed()
                if args.get_link:
                    print("Uploading. Keep this command running.", flush=True)
                    print("Link:", get_link(page, args.wait_minutes))
                else:
                    print("Preview only: attached, no link requested.")
            finally:
                if args.screenshot:
                    page.screenshot(path=args.screenshot)
                    print("Screenshot:", args.screenshot)
        finally:
            context.close()


DELETE_RE = re.compile(r"^\s*delete", re.I)
GONE_RE = re.compile(r"deleted|no longer available|expired|not found|doesn.t exist", re.I)
VISIBLE_ITEMS_JS = """() => Array.from(document.querySelectorAll('[role=menuitem],[role=dialog] button,[role=menu] button'))
  .filter(e => e.offsetParent !== null).map(e => (e.innerText || e.getAttribute('aria-label') || '').trim())"""


def transfer_id(page, link):
    """Open a share link and return the transfer id from the page it lands on."""
    page.goto(link, timeout=90000)
    page.wait_for_timeout(5000)
    found = re.search(r"/downloads/([0-9a-f]{20,})", page.url)
    if not found:
        raise UploadError(f"{link}: no transfer behind this link (already deleted?). Landed on {page.url}")
    return found.group(1)


def open_owner_page(page, link):
    """Open the owner's page of the transfer and make sure it is the same link."""
    page.goto(f"{SITE}transfers/sent/{transfer_id(page, link)}", timeout=90000)
    page.wait_for_timeout(6000)
    if link not in page_links(page):
        raise UploadError(f"{link}: not found among your sent transfers (signed in to the right account?).")


def delete_one(page, link, confirm):
    open_owner_page(page, link)
    # The panel reads: title, "1 file", "40.6 MB", "Sent ... ago".
    info = re.search(r"([^\n]+)\n\s*(\d[\d,]* files?)\n\s*([\d.,]+ [KMGT]?B)\n\s*(Sent[^\n]*)", page.inner_text("body"))
    print(f"Transfer: {link}  " + (f"'{info.group(1).strip()}'  ({', '.join(info.groups()[1:])})"
                                    if info else "(title not read)"))
    page.get_by_role("button", name="Transfer options menu").click(timeout=10000)
    page.wait_for_timeout(1500)
    item = page.get_by_role("menuitem", name=DELETE_RE).or_(page.get_by_role("button", name=DELETE_RE)).first
    if not item.count():
        raise UploadError(f"No Delete in the menu (shown: {page.evaluate(VISIBLE_ITEMS_JS)}). Run 'inspect'.")
    if not confirm:
        print("  Preview only: would delete. Add --yes to delete.")
        return
    item.click(timeout=10000)
    page.wait_for_timeout(1500)
    # The site asks in a banner: "Hold up - are you sure you want to delete this transfer?" [Delete] [Cancel]
    delete_button = page.get_by_role("button", name="Delete", exact=True)
    banner = page.locator("div", has_text=re.compile(r"sure you want to delete", re.I)).filter(has=delete_button).last
    yes = banner.get_by_role("button", name="Delete", exact=True)
    if yes.count() != 1:
        raise UploadError(f"Delete confirmation not found (shown: {page.evaluate(VISIBLE_ITEMS_JS)}).")
    yes.click(timeout=10000)
    page.wait_for_timeout(5000)
    page.goto(link, timeout=90000)
    page.wait_for_timeout(5000)
    if re.search(r"/downloads/[0-9a-f]{20,}", page.url) and not GONE_RE.search(page.inner_text("body")):
        raise UploadError(f"{link}: still opens after delete. Check your transfers on the site.")
    print("  Deleted: the link no longer opens the files.")


def run_delete(args):
    from playwright.sync_api import sync_playwright

    links = [l.strip() for l in args.links]
    bad = [l for l in links if not re.fullmatch(r"https://we\.tl/[\w-]+", l)]
    if bad:
        raise UploadError(f"Give short links like https://we.tl/t-xxxx, not: {bad}")
    with sync_playwright() as p:
        context = open_context(p, args, headless=not args.show)
        try:
            page = fresh_page(context)
            for link in links:
                try:
                    delete_one(page, link, args.yes)
                finally:
                    if args.screenshot:
                        page.screenshot(path=args.screenshot)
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
    up.add_argument("files", nargs="+", metavar="file_or_folder")
    up.add_argument("--title")
    up.add_argument("--get-link", action="store_true", help="press 'Get a link' (this uploads the files)")
    up.add_argument("--screenshot", help="save a picture of the final page")
    up.add_argument("--page-timeout", type=int, default=30, help="seconds to wait for the upload form")
    up.add_argument("--wait-minutes", type=int, default=60, help="how long to wait for the link")
    rm = sub.add_parser("delete", help="delete your own transfers by their share links")
    rm.add_argument("links", nargs="+", metavar="link")
    rm.add_argument("--yes", action="store_true", help="really delete (without it: preview only)")
    rm.add_argument("--screenshot", help="save a picture of the last page")
    args = parser.parse_args(argv)
    try:
        {"login": run_login, "inspect": run_inspect, "upload": run_upload,
         "delete": run_delete}[args.command](args)
    except UploadError as error:
        print("Error:", error, file=sys.stderr)
        return 1
    except ImportError:
        print("Error: Playwright is missing. Run: pip install -r requirements.txt", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
