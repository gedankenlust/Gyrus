<div align="center">

<img src="docs/icon.png" width="128" alt="Gyrus app icon">

# Gyrus

<p>
  Gyrus is a private, local-first macOS workspace for collecting useful web
  pages, reading without clutter, and understanding how websites are built.
  It combines bookmarks, responsive design inspection, technology and site
  structure analysis, notes, and optional local AI. Your library, extracted
  content, captures, and conversations stay on your Mac without an account,
  cloud sync, or telemetry.
</p>

[![Platform](https://img.shields.io/badge/platform-macOS%2014%2B-black?logo=apple)](#requirements) [![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE) [![Status](https://img.shields.io/badge/status-Stable%20release-2ea44f.svg?style=flat-square)](#project-status) [![Version](https://img.shields.io/badge/version-1.6.0-2ea44f.svg?style=flat-square)](#project-status) [![Built with Swift](https://img.shields.io/badge/Swift-SwiftUI-fa7343?logo=swift&logoColor=white&style=flat-square)](https://developer.apple.com/swiftui/) [![Backend: FastAPI](https://img.shields.io/badge/backend-FastAPI-009688?logo=fastapi&logoColor=white&style=flat-square)](https://fastapi.tiangolo.com/)

[**Download Gyrus**](https://github.com/gedankenlust/Gyrus/releases/tag/v1.6.0) · [All releases](https://github.com/gedankenlust/Gyrus/releases) · [Features](#features) · [Browser extension](#browser-extension) · [AI Brain](#ai-brain-optional) · [Build](#building-from-source)

</div>

---

> New here? [GETTING_STARTED.md](GETTING_STARTED.md) contains a complete
> English and German walkthrough.

## What is Gyrus?

<p align="center">
  <img src="docs/screenshots/main.png" width="900" alt="Gyrus main window">
</p>

Gyrus is a native macOS app for people who collect useful links and want to do
more than leave them in an endless list. It combines a fast bookmark library,
a focused Reader, and a Chromium-backed website inspector that exposes
responsive layouts, reusable components, design tokens, technologies,
navigation, and sitemap structure. Notes and optional local AI keep the
research attached to the page it came from.

Every selected bookmark opens into four clear top-level areas:

1. **Page** — metadata, a formatted Reader, and the live website.
2. **Design** — responsive renders, design evidence, architecture, navigation,
   and sitemap discovery.
3. **AI Brain** — page-grounded chat using your local Ollama model.
4. **Notes** — save individual notes with each bookmark; drafts stay available during the session if saving fails.

AI is optional. With AI disabled, Gyrus remains a complete local bookmark,
reading, and web-inspection app.

## Download and install

Download **`Gyrus.dmg`** from the
[current release](https://github.com/gedankenlust/Gyrus/releases/tag/v1.6.0),
open it, and drag Gyrus into Applications. Earlier builds remain available in
the [complete release list](https://github.com/gedankenlust/Gyrus/releases).

Gyrus is distributed with an ad-hoc signature because the project does not use
a paid Apple Developer membership. On first launch after each update:

- On current macOS versions, try opening Gyrus once, then go to
  **System Settings → Privacy & Security → Open Anyway**.
- On older macOS versions, Control-click Gyrus in Applications, choose
  **Open**, and confirm.

The released app is self-contained. Its local FastAPI backend, Python runtime,
and headless Chromium are included; users do not install Python, Playwright, or
a browser separately. The app bundle is roughly 490 MB, while the compressed
DMG is smaller.

## Why Gyrus?

- **Local-first.** Bookmarks live in SQLite on your Mac and can be exported at
  any time.
- **Native.** SwiftUI and AppKit provide a responsive three-column workspace,
  native selection, drag and drop, keyboard commands, and a menu-bar quick add.
- **Built for web design research.** Compare real desktop, tablet, and mobile
  renders; inspect colors, type, components, assets, layout, SEO,
  accessibility, network requests, and console output; then examine the
  detected technology stack, rendered navigation, and sitemap.
- **Page-grounded local AI.** For the bookmark you have open, Gyrus supplies
  the model with that page’s extracted text, structured data, site structure,
  and captured design evidence — not a search across your whole library.
- **Open source.** The Swift app, Python backend, browser companion, migrations,
  tests, and release scripts are all in this repository.

## Features

| Area | What it does |
|---|---|
| **Library** | List or grid view, folders, colored tags, Trash, sorting, pagination, resizable columns, and multi-selection |
| **Import and export** | Netscape bookmark HTML for Brave, Arc, Chrome, Firefox, and Safari; CSV, Markdown and plain text; one Markdown file for AI models; portable JSON backup and restore |
| **Search** | SQLite FTS5 over titles, URLs, tags, notes, and AI chats; optional meaning-based semantic search via local embeddings; similar bookmarks for the open page when it is indexed; global `⌥ Space` command palette |
| **Tag assignment** | Assign existing tags to one or many bookmarks and preserve every manually assigned tag |
| **Reviewable tag system** | With AI enabled, analyze 10 or more bookmarks together, review a proposed taxonomy, rename or remove categories, then apply it |
| **Page workspace** | Overview, structured Reader, translation, complete text copy, and a live `WKWebView` |
| **Design workspace** | Bundled Chromium captures desktop `1440×900`, tablet `834×1112`, and mobile `390×844` views, keeps recent inspections, and compares responsive states |
| **Design evidence** | Human-readable component patterns, colors, typography, CSS design tokens, layout, assets, SEO, accessibility, network, console, computed styles, and viewport PDF export |
| **Website intelligence** | Detects CMS, frameworks, builders, analytics, rendering approach, and web server evidence; maps rendered navigation and same-origin pages from sitemaps plus an internal crawl |
| **Notes** | Per-bookmark notes with explicit save, draft retention and visible errors |
| **AI Brain** | Chat and summaries about the selected bookmark’s page (not library-wide Q&A), plus site-structure awareness and optional Markdown mirroring |
| **Link maintenance** | Background dead-link checks, manual status correction, metadata refresh, favicons, descriptions, and preview images |
| **Browser extension** | Gyrus Saver sends the active browser tab to the Inbox and enriches it in the background |
| **Quick add** | Menu-bar command and configurable global shortcut save a URL without opening the main window |

## Privacy and security

Gyrus is designed around a local trust boundary:

- The backend listens only on `127.0.0.1:8080`.
- Browser pages cannot call the local API. Requests with a web Origin are
  rejected before they reach a route.
- Gyrus Saver has a fixed extension identity and a short-lived token for saving
  bookmarks. Browser Sync uses a separate revocable code to read the direct
  links of a single folder. Both credentials are restricted to their own routes.
- Page fetching and Chromium navigation block redirects and subresources that
  resolve to loopback, private, link-local, or reserved networks. An explicitly
  saved local development URL remains inspectable and is restricted to its
  original host.
- The database, backups, PID, and backend log use owner-only permissions.
- AI runs through a local Ollama server. Gyrus has no hosted model provider.
- Dependency auditing runs in CI, release inputs are pinned, and the standalone
  Python archive is verified by SHA-256 before it is bundled.

Gyrus still accesses the internet when you ask it to fetch a bookmark, load a
live page, refresh metadata, inspect a design, or check links. That traffic goes
directly from your Mac to the referenced website.

## Requirements

- **macOS 14 (Sonoma) or newer**
- Optional: [Ollama](https://ollama.com) for AI Brain, semantic search,
  translation, summaries, and taxonomy review

No Apple Developer membership, Python installation, or external Chromium is
required to run the released app.

## Browser extension

The **Gyrus Saver** companion supports Chromium browsers such as Chrome, Brave,
Arc, and Edge.

### Install from a release

1. Download **`Gyrus-Saver-v1.6.0.zip`** from the same GitHub release as the
   DMG and unzip it.
2. Open `chrome://extensions`, `brave://extensions`, or the equivalent page.
3. Enable **Developer mode**.
4. Choose **Load unpacked** and select the unzipped `extension` folder.
5. Pin Gyrus Saver to the toolbar.

When updating from an older development build, remove the old extension first
and then load the new folder. The secured extension has the stable ID
`eoffmpeogpjblmimnhmhddelahenfdpg`.

To verify it, open any normal web page and click Gyrus Saver. The popup confirms
the save, and the bookmark appears in Gyrus under **Inbox**. Gyrus must have
been opened once after a Mac restart so its local backend is running.

### Compact bookmarks bar

In **Export Bookmarks → HTML**, select a folder and turn on **Icons only in the
bookmarks bar**. Direct links export with empty names, using cached favicons
where available. Subfolders retain their names and link titles. Import the
file through Brave’s bookmark manager. If Brave places the links in an import
folder, move the desired links to the bookmarks bar.

For a live connection, select a folder in the same export sheet and choose
**Browser Sync → Copy new pairing code**. Open **Gyrus Saver → Extension
options** in Brave or Chrome, paste the code and grant bookmark access.
The extension checks the folder every minute while Gyrus is running. It mirrors
direct links as icons and skips URLs already on the bar. Only bookmarks created
by this connection and still in its original form are managed by Gyrus.
Brave supplies the icons for synced links, which can require opening the page.

Use **Disconnect** in the extension to stop syncing and keep the bookmarks
already on the bar. In Gyrus, **Revoke pairing code** withdraws access to the
folder. Copying a new code replaces the previous one.

## AI Brain (optional)

Enable AI under **Settings → AI**, connect Ollama, and choose separate text and
embedding models. Gyrus then gains:

- **Page-grounded chat** on the bookmark you selected — the model sees that
  page’s extracted content (and, when relevant, site structure or design
  evidence), not an automatic retrieval pass over your entire library;
- persistent conversation history per bookmark;
- article, JSON-LD, table, YouTube, site-structure, and design context for
  that page;
- local summaries, Reader translation, and tag-system review;
- **semantic search** in the library (find bookmarks by meaning via local
  embeddings) — separate from chat;
- an optional Markdown mirror that follows the folder structure and can be
  opened in Obsidian, Logseq, or any editor.

This is page-grounded local AI plus optional semantic library search. It is
not classic RAG-style “ask once, retrieve relevant chunks from the whole
corpus, then answer.” Multi-bookmark Q&A is on the roadmap.

The database remains authoritative. The Markdown mirror is portable output,
not a second hidden database. Clearing the Brain removes only files that Gyrus
can identify as generated; unrelated notes in a selected vault are preserved.

### Export for AI models

**Export Bookmarks → For AI** writes the whole library, or one folder with its
subfolders, as a single Markdown file: grouped by folder, with each bookmark's
title, URL, tags, date, description and AI summary. Upload it to ChatGPT,
Claude, Gemini or a local model to ask questions about your bookmarks. Your own
notes are left out unless you turn on **Include my notes**, since the file is
meant to be handed to an AI service. Page text is not included; it would make
the file too large for most models. A thousand bookmarks come to roughly
100,000–200,000 tokens, so export a folder at a time for very large libraries.

## Architecture

```text
Gyrus.app (SwiftUI + AppKit)
    |
    | supervises a child process over loopback
    v
FastAPI on 127.0.0.1:8080
    |-- routers and Pydantic request boundaries
    |-- services for scraping, responsive capture, site mapping, search, AI, and jobs
    |-- SQLAlchemy + Alembic
    `-- SQLite + FTS5 + sqlite-vec

Optional local services:
    Ollama on 127.0.0.1:11434

Browser companion:
    save -> fixed extension ID and scoped save token -> new bookmark
    sync -> fixed extension ID and folder pairing code -> direct links
```

Repository layout:

```text
Gyrus/                  SwiftUI app
  Models/               Codable domain models
  Services/             Stores, API client, settings, backend launcher
  Views/                Sidebar, library, preview, Design, Brain, settings
  Resources/            Assets, Info.plist, localization catalog
GyrusTests/             XCTest suite
backend/                FastAPI backend
  models/ schemas/      database and API models
  routers/ services/    endpoints and application logic
  alembic/ tests/       migrations and pytest suite
extension/              Gyrus Saver Manifest V3 companion
generate_xcodeproj.py   deterministic Xcode-project generator
release.sh              tested build, packaging, checksum, and publish flow
```

## Where data lives

| Data | Location |
|---|---|
| SQLite database, backups, favicons, images, snapshots | `~/.gyrus/` |
| Backend PID, log, and Python bytecode cache | `~/Library/Application Support/Gyrus/` |
| AI Brain Markdown mirror | The `Gyrus Brain` folder selected by the user |
| Application and bundled runtime | `/Applications/Gyrus.app` |

Use Gyrus's export tools before manually deleting these locations.

## Building from source

The backend needs Python 3.11.5 or newer within 3.11.

```sh
git clone https://github.com/gedankenlust/Gyrus.git
cd Gyrus

cd backend
python3 -m venv venv
source venv/bin/activate
pip install --require-hashes -r requirements.lock
cd ..

python3 generate_xcodeproj.py
open Gyrus.xcodeproj
```

Run Gyrus from Xcode with `⌘R`. Built apps prefer the bundled runtime. Set
`GYRUS_USE_REPO_BACKEND=1` in the Xcode scheme to use `backend/venv` during
development. Release builds require the self-contained runtime produced by:

```sh
cd backend
./build_python_runtime.sh
```

The runtime is generated locally and intentionally ignored by Git. Production
inputs are in `backend/requirements-runtime.in`; both runtime and development
installations use complete, hashed lock files. After dependency changes, run:

```sh
uv pip compile backend/requirements-runtime.in --python-version 3.11.5 --universal --generate-hashes -o backend/requirements-runtime.lock
uv pip compile backend/requirements.txt -c backend/requirements-runtime.lock --python-version 3.11.5 --universal --generate-hashes -o backend/requirements.lock
```

Then rebuild the runtime. The build verifies its package manifest, input/lock
hashes and required browser components, rejecting missing or stale runtimes.
The manifest is a consistency check; code signing seals the packaged files.

## Testing

```sh
# Swift app
xcodebuild test -project Gyrus.xcodeproj -scheme Gyrus \
  -destination 'platform=macOS' CODE_SIGNING_ALLOWED=NO

# Backend
backend/venv/bin/pytest -q

# Dependency audit
uvx pip-audit -r backend/requirements.lock
```

The release script repeats the regression tests, builds the Release app,
applies an ad-hoc signature with Hardened Runtime on Gyrus, verifies sealed
resources, starts bundled Chromium as a smoke test, creates the DMG and
extension archive, and writes SHA-256 checksums. Build products are written to
`~/Builds/Gyrus/` by default, not into the Git checkout.

## Project status

**Current release: v1.6.0.** Gyrus is ready for regular local use and is
protected by automated backend and macOS regression tests. The project remains
actively developed, so new releases may refine workflows and stored-data
formats; migrations and export paths are maintained where data is affected.

The release is ad-hoc signed but not notarized. This keeps distribution possible
without a paid Apple Developer membership, at the cost of the one-time
Gatekeeper confirmation described above.

Results can vary on websites that block automation, require a login, or use
unusual page structures. Exporting important bookmark data before an update is
still good practice.

## Roadmap

- Multi-bookmark AI questions across a selected set or the full library
  (retrieve relevant pages, then answer — closer to classic RAG)
- A richer vault graph beyond neighbor links, if the Markdown mirror is used as a graph outside Gyrus
- A signed and notarized build if the project later adopts the Apple Developer
  Program
- A Safari extension distributed to other people. A local unsigned build for
  this Mac is described in `extension/SAFARI.md`

## FAQ

**Does Gyrus upload my bookmarks or prompts?**

No. Gyrus has no account system, sync backend, telemetry endpoint, or hosted AI
provider. Website requests and local Ollama requests originate on your Mac.

**Is this RAG?**

Not in the usual sense. Chat is grounded in the **currently selected** page.
Embeddings power optional **semantic search** over your bookmarks. Asking one
question that automatically pulls evidence from many bookmarks is not shipped
yet; see the roadmap.

**Is AI required?**

No. Page, Design, Notes, folders, tags, search, imports, exports, and maintenance
features work without Ollama. The AI Brain tab is hidden while AI is disabled.

**Do I start the backend manually?**

No. Gyrus starts and supervises its bundled backend.

**Why is the app large?**

The release includes Python and a Chromium headless shell so Design inspection
works immediately and consistently on another Mac.

**Which browsers can I import from?**

Anything that exports standard Netscape bookmark HTML, including Brave, Arc,
Chrome, Firefox, and Safari.

**Is Windows or Linux supported?**

No. Gyrus is a native macOS application.

## Contributing

Contributions are welcome. Read [CONTRIBUTING.md](CONTRIBUTING.md) before adding
files because `Gyrus.xcodeproj` is generated by `generate_xcodeproj.py`.

Do not commit local runtimes, build products, databases, DMGs, agent folders,
or editor state. The repository's `.gitignore` covers shared build artifacts;
personal agent and editor folders belong in your global Git ignore or local
`.git/info/exclude`.

## License

[MIT](LICENSE) © Gyrus contributors.

## Acknowledgements

Gyrus is built with [SwiftUI](https://developer.apple.com/swiftui/),
[FastAPI](https://fastapi.tiangolo.com/), [SQLAlchemy](https://www.sqlalchemy.org/),
[Alembic](https://alembic.sqlalchemy.org/), [Playwright](https://playwright.dev/),
and [Ollama](https://ollama.com/). Third-party license information is collected
in [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
