<h1 align="center">wetransfer-uploader</h1>

<p align="center"><b>Get a WeTransfer link from one command. No dragging files.</b></p>

<p align="center">
  <img alt="Python 3.9+" src="https://img.shields.io/badge/python-3.9%2B-3776AB?logo=python&logoColor=white">
  <img alt="MIT licence" src="https://img.shields.io/badge/licence-MIT-green">
  <img alt="Unofficial" src="https://img.shields.io/badge/WeTransfer-unofficial-lightgrey">
</p>

<p align="center"><img src="assets/demo.svg" alt="Demo: sign in, preview, then get a link" width="760"></p>

> **Unofficial tool.** It is not made or approved by WeTransfer.
> Read WeTransfer's terms of service before you use automation with your account.
> The animation above is an example, not a recording.

## What it does

- Uploads your files **and folders** to **your own** WeTransfer account.
- Keeps sub-folders, so the person receiving can browse them. No zip needed.
- Sets the title and gives you the `we.tl` link.
- Runs in the background. You only see a window when you sign in.
- Never asks for your password. You type it on WeTransfer's own page.

## How it works

```mermaid
flowchart LR
    A[Sign in once] --> B[Preview]
    B --> C[Get the link]
    C --> D[Share the link]
```

## What you need

| You need | Notes |
|---|---|
| Python 3.9 or newer | [python.org/downloads](https://www.python.org/downloads/) |
| Git | [git-scm.com](https://git-scm.com/downloads) |
| Chrome, Brave or Edge | Any one of them |
| A WeTransfer account | Your plan's file size limits apply |

## Install

```bash
git clone https://github.com/c7xto/wetransfer-uploader.git
cd wetransfer-uploader
pip install -r requirements.txt
```

## Use

### Step 1. Sign in (one time)

```bash
python wetransfer_upload.py login
```

A browser window opens. Sign in to WeTransfer, then **close the window**.

### Step 2. Preview

```bash
python wetransfer_upload.py upload "plans.pdf" --title "Plans v1" --screenshot preview.png
```

No link is made. Open `preview.png` and check the file name, the title,
how long the file is kept, and the **Get a link** button.

### Step 3. Get the link

```bash
python wetransfer_upload.py upload "plans.pdf" --title "Plans v1" --get-link
```

Wait for the line that starts with `Link:`. Do not stop the command before that.

### More than one file

```bash
python wetransfer_upload.py upload "plans.pdf" "photos.zip" --title "Site pack" --get-link
```

### A whole folder

```bash
python wetransfer_upload.py upload "Site Photos" --title "Site photos" --get-link
```

You can mix folders and single files:

```bash
python wetransfer_upload.py upload "Site Photos" "summary.xlsx" "letter.pdf" --title "Site pack" --get-link
```

- Sub-folders are kept.
- `Thumbs.db`, `desktop.ini`, `.DS_Store` and Office `~$` lock files inside folders are skipped. Your folder is not changed.
- To skip them, the tool uploads a temporary copy of that folder, so you need free disk space for it.
- Empty files stop the upload, and the tool names them. Empty sub-folders are not sent.
- Preview first. The picture shows each folder with its number of items.
- If the site says the path is too long, give the top folder a shorter name.

### Delete old transfers

```bash
python wetransfer_upload.py delete https://we.tl/t-AAAA https://we.tl/t-BBBB
python wetransfer_upload.py delete https://we.tl/t-AAAA https://we.tl/t-BBBB --yes
```

- Without `--yes` it only shows the title, file count and size of each transfer. Nothing is deleted.
- With `--yes` it deletes each one, then opens the link again to check it no longer gives the files.
- It works only on transfers in your own account (Sent). A deleted transfer cannot be brought back.

## Options

| Option | Where it goes | What it does |
|---|---|---|
| `--title "text"` | after `upload` | Sets the title of the transfer |
| `--get-link` | after `upload` | Uploads the files and prints the link |
| `--screenshot name.png` | after `upload` | Saves a picture of the page |
| `--wait-minutes 120` | after `upload` | Waits longer for big files (normal: 60) |
| `--show` | **before** `upload` | Shows the browser window |
| `--browser "path"` | **before** `upload` | Uses the browser you choose |

Example: `python wetransfer_upload.py --show upload "plans.pdf"`

## Keep it safe

- How long a file is kept, and who can open it, come from **your account settings**. Check them in the preview.
- Anyone who has a public link can open it. Share it with care.
- Your sign-in is saved in the folder `.wetransfer-uploader` in your home folder.
  Treat this folder like a password. Delete it to sign out of this tool.
- The tool only presses **Get a link**. It does not send emails.
- It does not solve CAPTCHAs.

## If something goes wrong

| Message or problem | What to do |
|---|---|
| `Close the tool's browser window first` | Close the window that this tool opened, then try again |
| `No file field found` | You may be signed out. Run `login` again |
| `Could not switch to link mode` | The website may have changed. See below |
| `No link appeared in time` | Look in **Transfers** on WeTransfer before you try again |
| `Playwright is missing` | Run `pip install -r requirements.txt` |
| Sign-in page shows an error | Try **Get a login code**, or turn off ad blocking for that page |

**If the website changed:** run `python wetransfer_upload.py inspect`. It lists the buttons and boxes on the page.
The list can show your account details, so check it before you share it.

## What has been tested

- Windows 11 with Brave.
- A 100 MB file returned its link (with the window visible).
- Hidden mode was checked with a preview.
- Not tested yet: macOS, Linux, Chrome, Edge, and very large files.
- The WeTransfer page must be in English.

## For developers

```bash
python -m unittest discover -s tests
```

The tests use a local copy of a simple page. They never contact WeTransfer.
See [CONTRIBUTING.md](CONTRIBUTING.md).

## Licence

[MIT](LICENSE)
