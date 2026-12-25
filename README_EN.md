<!-- OpenAver: free open-source desktop GUI JAV metadata scraper & manager. No Docker, no CLI,
one-line install (Windows/macOS). Reads NFO + covers already organized by JavSP/EverAver/MDCX/
Jellyfin/Emby without re-scraping. Cover-wall browser with actress as a first-class entity
(cup/age/height sort, cross-language alias) plus a library-insights dashboard. 8 built-in scrape
sources (JavBus/Jav321/JavDB/DMM/D2Pass/HEYZO/FC2/AVSOX) + optional Metatube federation (30+)
+ custom YAML sources an AI agent can write for any site with per-title pages. The desktop app can
also connect to a library hosted on a NAS or another PC. Optionally exports NFO + covers to
Jellyfin/Emby/Kodi. Built-in WebXR player: browse the cover wall and watch in a VR headset's own
browser, no headset app to install (tested on Quest 2). AI-operable REST API, 3,300+ tests, MIT. -->

<h1 align="center">OpenAver</h1>

<p align="center">
  <strong>Your ID collection — browse by cover, find by actress.</strong><br>
  Works right after install on Windows/Mac, no Docker, no command line · Browse what you've already organized right away · Watch in a VR headset, straight from its browser
</p>

<p align="center">
  <strong><a href="https://openaver.slive.uk/install">Install guide</a></strong> ·
  <a href="https://openaver.slive.uk/">Live demo</a> ·
  <a href="https://openaver.slive.uk/about">Tour</a> ·
  <a href="https://github.com/slive777/OpenAver/releases/latest">Download</a>
</p>

![Platform](https://img.shields.io/badge/platform-Windows%20%7C%20macOS%20%7C%20Linux-0078D6.svg)
![GitHub Release](https://img.shields.io/github/v/release/slive777/OpenAver)
![Downloads](https://img.shields.io/github/downloads/slive777/OpenAver/total?color=success)
![Stars](https://img.shields.io/github/stars/slive777/OpenAver)
![License](https://img.shields.io/badge/License-MIT-yellow.svg)
![Tests](https://img.shields.io/github/actions/workflow/status/slive777/OpenAver/test.yml?label=tests%203%2C300%2B)

English | **[繁體中文](README.md)**

![Actress wall, sortable by cup size, age, and height](docs/screenshots/showcase-actress.png)

Point OpenAver at the folder where you keep your videos and it turns them into a cover wall: click a cover to see stills, click an actress to see all her titles, click a tag to find similar ones. Whatever's missing, one click fills it in from the web.

**The "Open" in OpenAver means you're never locked in:**

- **Open to come in**: collections already organized by JavSP, MDCX, EverAver, or Jellyfin/Emby are read as-is, no re-scraping. All it needs is a cover and an NFO (a small data file with the title, actress, and tags) next to the video.
- **Open to leave**: Jellyfin/Emby/Kodi recognize the data files and covers it writes. If you ever stop using OpenAver, everything is still in your own folders.
- **Open source**: MIT licensed and free.

**By default, nothing about your videos is changed, moved, or deleted.** Only when you press "Organize" or turn on "Scheduled Organize" does it rename or move files, following the rules you set, and it never deletes.

**100% local** — no data collection, no uploaded file info. Network requests are only used to scrape publicly available metadata.

## Core Features

- **Cover wall**: click a cover to see stills; click an actress, tag, or maker to narrow it down step by step.
- **Actress wall**: sort by cup size, age, or height. Set up aliases and her stage names and old names collapse into one card.
- **Fill in what's missing**: missing covers and NFOs in one click. Only empty fields are filled, and your videos aren't touched.
- **Search & organize**: drag files in and their IDs are recognized automatically. Check the cover first, then decide whether to rename and move.
- **VR headset**: designed for watching JAV, with every control on one hand. Pick by cover, spread the stills around you, and switch titles or parts without taking the headset off.
- **NAS / cloud drive**: the originals are never moved or changed; it generates `.strm` files for Emby and Kodi to play.
- **AI assistant**: paste a link to an article, and it looks up the titles and builds a page with their covers.

👉 [Take the tour](https://openaver.slive.uk/about) · [Browse the live demo](https://openaver.slive.uk/) (fictional movie posters, zero NSFW, safe even if your boss walks by)

<details>
<summary>More screenshots</summary>

| Showcase: videos | Showcase: single title |
|-------------------|---------------|
| ![Grid](docs/screenshots/showcase-grid.png) | ![Detail](docs/screenshots/showcase-detail.png) |

| Search | Actress search |
|--------|------------------|
| ![Search](docs/screenshots/home-en.png) | ![Search](docs/screenshots/search-detail.png) |

![Search demo](docs/screenshots/demo2.gif)

</details>

---

## Installation

First time? Just follow the [illustrated guide](https://openaver.slive.uk/install).

**Windows**: download [`OpenAver-Windows-Setup.bat`](https://github.com/slive777/OpenAver/releases/latest/download/OpenAver-Windows-Setup.bat) and double-click it, or open PowerShell and paste:
```powershell
irm https://raw.githubusercontent.com/slive777/OpenAver/main/install.ps1 | iex
```

**macOS / Linux**: open Terminal and paste:
```bash
curl -fsSL https://raw.githubusercontent.com/slive777/OpenAver/main/install.sh | bash
```

It downloads the latest version and clears the system's security block for you. Upgrading keeps your settings, and a short tour greets you on first launch.

> 🐧 **Linux** runs in your browser and can start on boot, see [`docs/linux-server.md`](docs/linux-server.md).  
> 🗄️ **Synology NAS**: install the `.spk` manually (beta), see [`docs/synology.md`](docs/synology.md).  
> 📦 Prefer the ZIP? Get it from [Releases](https://github.com/slive777/OpenAver/releases/latest). There's one extra step to clear the security block, explained in the included document.

---

## Full Features & Specs

<details>
<summary>Platforms, sources, and what each page can do</summary>

| Item | Details |
|------|---------|
| **Platform** | Windows 10/11 · macOS (Apple Silicon, M1 and later) · Linux x86_64 (server edition, browser-based) |
| **Install** | One-line command or double-click installer, no Docker, everything runs in the GUI |
| **Scrape sources** | Queries 8 at once: JavBus, Jav321, JavDB, DMM, D2Pass, HEYZO, FC2, AVSOX; 2 more need manual verification; can add Metatube (30+), or ask an AI to add custom sources |
| **Media player output** | Organizing can generate the NFO and covers Jellyfin/Emby/Kodi need |
| **Phone & tablet** | Phones/tablets on the same Wi-Fi can browse it in a browser; closed to the outside world by default, password optional |
| **Library on a NAS** | The desktop app connects to it; your own player, subtitles, and human verification aren't limited by the browser |
| **AI translation** | Titles and synopses into your UI language: Ollama (local, free)/Gemini/Claude/OpenAI-compatible endpoints |
| **License** | MIT, no account, no data uploaded |

**Library Manager**
- Reads `.nfo` files, covers (`-poster`, `fanart`, `folder`…), and `extrafanart/` organized by other tools, then lists titles missing an NFO or cover.
- Aliases for actresses and tags: Chinese/Japanese/English names, stage names, and post-retirement names all lead to the same list of titles.
- Drag sources into the order you want; one click switches to "Uncensored Mode" and uses uncensored sources only.
- Organizing takes subtitles along and keeps VR projection tags (`_180_LR`, `mkx200`) and part numbers.

**Showcase**
- Stack filters by actress, tag, maker, director, and series; switch between landscape covers and portrait cards in one click; uncensored covers auto-crop to the face.
- Collected actresses show their age on release day, like `(28y)`. Similar exploration (the wand) finds titles like this one, even offline.
- Multiple versions of a title, or files split into parts, become one card, and parts play on automatically. A `.srt` with the same filename shows up by itself.
- Export an offline page to browse without opening the app.

**VR headset**
- How to turn it on: switch to "Server", turn on "VR mode" under Settings → System Settings, then open the https address shown there in the headset's browser. The first visit shows a "not secure" warning; choose Advanced, then proceed.
- VR titles play in 180° 3D. Regular titles play on a big screen you can drag up to the ceiling when you're lying down. Stills spread out around you, and you can jump to any part of a multi-part title.
- On Quest you can put the controllers down: pinch to pause, swipe your thumb left or right to skip.
- Tested on Quest 2 only. Quest 3, Pico, and Vive should work; Apple Vision Pro is not supported. Formats a browser can't play (some mkv and wmv files) won't play in the headset either.

**Search**
- Drag in files or a folder to recognize IDs in batch and fetch covers and stills. A folder is read at its top level only; add your whole library under "Library Manager".
- Type an actress, series, director, or maker to find titles (JavBus and DMM take turns, and DMM includes pre-orders). ID-prefix search works with JavBus only.
- The wishlist keeps titles you don't own yet and clears them once they're in your library. "Scheduled Organize" tidies your finished-downloads folder every 12 hours.

**Library Insights**
- Charts for count, year, maker, actress, tag, director, and series. Click to stack filters, then jump to Showcase to see those titles.

**Read-only sources (NAS / cloud drive)**
- Mark a source "Read-only" and it's only ever read: the NFO, covers, stills, and `.strm` files go to an output folder you choose.
- Since Jellyfin 10.11.7, a `.strm` can only hold a URL; one with a disk path won't play. If you already have a URL (for example through Alist / OpenList), fill in the start of it in "Playback-side path mapping", e.g. `/volume1/cloud` → `http://nas:5244/d/115`.
- When two machines see different paths, one replacement rule rewrites them automatically, existing `.strm` files included.

**More sources**
- Connect a self-hosted [Metatube](https://github.com/metatube-community/metatube-sdk-go) for 30+ more, covering uncensored titles and niche makers.
- Custom sources: Chinese-language videos, anime, a studio's own official site. If each title has its own ID page and needs no login, an AI can add the site for you, see [`docs/custom-sources.md`](docs/custom-sources.md).
- To have similar exploration compare how covers look as well, see [`docs/external-ai.md`](docs/external-ai.md).

**AI assistant**
- Works with AI tools that can run commands on your computer, such as Claude Code, Codex, Cursor, Gemini CLI, Google Antigravity, and OpenClaw.
- Have it read this description and it knows what to do (copy the command from the top of the "Help" page): `curl http://localhost:<port>/api/capabilities`
- Things you can say: "Add my top 20 actresses by video count to Favorites", "Every Monday, check whether my collected actresses have new titles, and add them to the wishlist".
- Want an AI to install OpenAver and do the first setup? Give it [`docs/ai-install.md`](docs/ai-install.md).

</details>

---

## FAQ

<details>
<summary>NAS, VR, backups, whether it touches your files… 13 questions</summary>

**Can videos organized by OpenAver be used with Jellyfin/Emby/Kodi, or alongside them?**
Yes. Organizing also generates the NFO and cover art, and the video stays where it is. Jellyfin, Emby, and Kodi show it once they scan the folder. OpenAver handles finding titles and browsing; they handle playback.

**My videos are on a NAS or cloud drive and I don't want them moved or changed — can I still use OpenAver?**
Yes. Mark the folder "read-only": the originals are untouched, and data files and covers go to a local folder. External drives work too. It can also generate `.strm` files for Emby/Kodi to play (since Jellyfin 10.11.7 a `.strm` can only hold a URL, see above).

**Will OpenAver move, rename, or delete my files?**
Only when you press "Organize" or turn on "Scheduled Organize" are files renamed or moved, and it never deletes; a same-name file warns you first. Nothing else touches your videos, and filling in missing metadata only adds an NFO and cover next to them.

**I want to switch computers or back things up — what do I need to copy?**
Your settings, library database, actress photos, thumbnails, and wishlist covers all live together in `app/output/`; copy that one folder to move machines or back up.

**Does it work on Mac? Do I need Docker?**
Yes. Apple Silicon only (M1 and later), one command or a ZIP, no Docker.

**My library is on a NAS — can the desktop app connect to it directly?**
Yes. Run OpenAver on the NAS (Synology package or Linux) or another computer, then enter its address and password under "Connect" in the desktop app's sidebar. Compared with a browser you get three extras: your own player (which can read `.srt`), the JavLibrary / FC2-javten human verification, and opening the folder a video is in. If paths differ, set up a path mapping. The host needs 0.17.7 or later.

**Can I browse the videos on my computer from my phone or tablet?**
Yes. On the same Wi-Fi, turn on "Server" in Settings and open the URL in your phone's browser.

**How is VR playback in OpenAver different from a regular VR player?**
It's designed for watching JAV, and one hand controls everything, left or right.
- **Pick by cover**: open the headset's browser and there's your cover wall. No scrolling through filenames, no app to install.
- **Switch titles with the headset on**: similar titles line up as a wall of covers, click one to switch. For multi-part titles, click the part you want.
- **Stills all around you**: the video keeps playing, just turn your head.
- **Put the picture where you want it**: if a scene makes you look down, hold the trigger and pull the picture up in front of you. If people look too big, push the thumbstick to shrink them.

Turn on "Server" and "VR mode" in Settings and you're set. Tested on Quest 2 only so far; Apple Vision Pro is not supported.

**What if one of the built-in scrape sources stops working?**
The 8 sources fill in for each other, so if one fails the rest can still find the title. You can also connect Metatube, or ask an AI to add a source.

**Can I get metadata for titles the built-in sources don't have (Chinese-language videos, anime)?**
Yes. If each title on that site has its own ID page and needs no login, ask an AI to add it as a custom source. After the title is in your library, pick it when you use ⋯ → Re-scrape in the lightbox.

**Can I still get metadata for titles the official sites have taken down?**
Yes. In the desktop app, JavLibrary and FC2-javten open a window for you to click once, then the result is filled in automatically. Manual exact-ID lookup only: no batch search, and not available to AI.

**Can AI tools operate OpenAver?**
Yes. OpenAver has a local description file for AI to read. Tools like Claude Code and Cursor read it with one command, then can organize your library, favorite actresses, and add tags.

**On Windows, can it keep running in the background after I close the window?**
Yes — it minimizes to the system tray and keeps running; click the icon to reopen. Clicking the X asks whether to exit or minimize, with a "don't ask again" option; change this later under Settings → System.

</details>

---

## Developer Guide

<details>
<summary>Tech stack · Run from source · Directory structure · Building</summary>

### Tech Stack

| Layer | Technology |
|-------|-----------|
| **Backend** | FastAPI (Python 3.12) |
| **Frontend** | Jinja2 + DaisyUI + Tailwind CSS + Alpine.js 3.x + Fluent Design 2 |
| **Animation** | GSAP 3.14+ + Motion Adapter (reduced-motion support) |
| **Desktop** | PyWebView (Windows/macOS) |
| **Database** | SQLite (WAL mode) |
| **Testing** | Pytest (3,300+ tests) |

### Run from Source

**Prerequisites**: Python 3.12 (matches the packaged build), Chrome/Edge, [WebView2 Runtime](https://go.microsoft.com/fwlink/p/?LinkId=2124703) (Windows 10/VM)

```bash
git clone https://github.com/slive777/OpenAver.git
cd OpenAver
python3 -m venv venv
source venv/bin/activate  # Windows: venv\Scripts\activate
pip install -r requirements.txt
python scripts/fetch_vendor.py   # Download third-party frontend files (once; run again if pages go blank after a branch switch or pull)

# Development mode (hot reload); on Linux/macOS ./run.sh checks for missing third-party files first
uvicorn web.app:app --reload --reload-include 'locales/*.json' --host 127.0.0.1 --port 8000

# Desktop mode (Windows)
python windows/launcher.py
```

### Running Tests

```bash
source venv/bin/activate
pytest
```

### Directory Structure

```
OpenAver/
├── web/                # Web GUI (FastAPI)
│   ├── routers/
│   │   ├── capabilities.py  # 🌟 AI Manifest — self-describing definitions for every endpoint (single file)
│   │   └── ...              # Other business endpoints (search / scanner / scraper / actress / ...)
│   ├── templates/      # HTML templates (DaisyUI + Fluent Design 2)
│   └── static/         # CSS/JS assets (modular JS, theme CSS)
├── core/               # Core logic
│   ├── scrapers/       # Modular scrapers (JavBus/JavDB/Jav321/FC2/AVSOX/DMM/D2Pass/HEYZO + manual sources JavLibrary/FC2-javten)
│   ├── database/       # SQLite data layer package (connection/video/actress/alias/tag_alias/migrate, WAL)
│   ├── metatube/       # Metatube federation integration
│   ├── similar/        # Rule-based similar-title ranking (tag IDF + series/maker/actress)
│   ├── focal/          # Uncensored-cover face-focus cropping
│   ├── gallery_scanner.py    # Folder scanning & library import (reads existing NFO/covers)
│   ├── organizer.py    # File organizing + null-value fallback guards
│   ├── readonly_producer.py  # Read-only source → NFO/cover/.strm output
│   ├── path_utils.py   # Cross-platform path handling (file:// URI)
│   ├── i18n.py         # i18n core (t() / fallback chain)
│   └── translate_service.py  # AI translation (Ollama/Gemini/Claude/OpenAI Compatible)
├── locales/            # 5-locale JSON (zh_TW/zh_CN/ja/en/ko)
├── tests/              # Test suite (Pytest)
└── windows/            # Windows launcher (PyWebView)
```

### Building Packages

```bash
source venv/bin/activate
python build.py          # Windows
python build_macos.py    # macOS
```

</details>

---

## Community & Reporting Issues

App won't start? Check "Troubleshooting" in `README.txt` inside the install folder first. Still stuck? You can reach me here:

| Channel | Best For |
|---------|----------|
| [GitHub Issues](https://github.com/slive777/OpenAver/issues) | Bug reports, feature requests, dev discussions |
| [Telegram group](https://t.me/+J-U2l96gv0FjZTBl) | Privacy-sensitive issues, direct screenshot/video uploads |

**When reporting, please include**: a description, steps to reproduce, OS version, and the log file (from the Debug startup script).

---

## Acknowledgements

Thanks to FastAPI, PyWebView, GSAP, DaisyUI, Tailwind CSS, Alpine.js, Apache ECharts, and other open-source projects. Full list and licenses: [`docs/THIRD_PARTY.md`](docs/THIRD_PARTY.md).

## License

MIT License

---

<details>
<summary>⚠️ Disclaimer</summary>

This project is intended for personal, non-commercial use only. By using OpenAver, you agree to:
- Respect the terms of service of any website you scrape
- Use reasonable request rates
- Not use this software for commercial purposes

You assume full responsibility for any consequences arising from your use of this project.

</details>
