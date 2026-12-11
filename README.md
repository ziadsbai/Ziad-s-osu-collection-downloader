# Ziad's osu collection downloader

A Windows desktop app for downloading beatmapsets from an [osu!collector](https://osucollector.com/) collection and preparing the result for osu!. It provides a dark, osu!-inspired interface for inspecting collections, managing downloads, and tracking progress.

![Application preview](assets/ui-preview.png)

## Features

- **Browse osu!collector inside the app** and start a collection download with one click from its page.
- **Inspect a collection** using its URL or numeric collection ID.
- **Browse collection maps** with live search and sorting by artist, title, difficulty count, or set ID.
- **Inspect individual beatmapsets** with cover art, artist, mapper, difficulty names, and any stars/BPM/length/mod metadata supplied by osu!collector.
- **Save maps locally** with a persistent Collect / Collected toggle, separate from download status.
- **Preview collection details** including its name, uploader, beatmapset count, difficulty count, and favourites.
- **Download in parallel** with configurable concurrency.
- **Readable `.osz` filenames** using artist, song title, and beatmapset ID. Older ID-only files are renamed when possible rather than downloaded again.
- **Mirror fallback** when a download host is unavailable.
- **Validate `.osz` files** before keeping them.
- **Resume/update downloads** by skipping already-downloaded valid beatmapsets.
- **Retry failures** without needing to download successful files again.
- **Generate `collection.db`** from the available difficulty checksums so the collection can be imported into osu!stable.
- **Track progress** in the downloads page and activity log.
- **Remember settings** such as the output folder and download options between launches.

## Download

### Ready-to-run Windows app (.exe)

**[Open the latest successful Windows build and download the executable](https://github.com/ziadsbai/Ziad-s-osu-collection-downloader/actions/workflows/build-windows.yml)**

1. Open the latest successful **Build Windows executable** workflow run.
2. Scroll to the **Artifacts** section at the bottom of the run summary.
3. Download `ziads-osu-collection-downloader-windows-x64`.
4. Extract the ZIP file and run `ziads-osu-collection-downloader.exe`.

The executable is currently published as a GitHub Actions artifact rather than in the source-code file list. Build artifacts are retained for 30 days; a new successful build creates a fresh download.

### Project source code

To download the source code instead, use GitHub's **Code → Download ZIP** menu on the repository page.


The workflow runs automatically on pushes to `main` and can also be started manually using **Run workflow**.

## Run from source

**Requirements:** Windows 10 or 11 and Python 3.10 or newer. The standard Python installer includes Tkinter on Windows.

1. Download or clone this repository.
2. Extract the project folder if downloaded as a ZIP.
3. Install the app dependencies with `py -3 -m pip install -r requirements.txt`.
4. Double-click `run.bat`, or run `py -3 app.py` from Command Prompt in the project folder.
5. Click **Browse osu!collector**, open a collection, and press **Download collection** once. The app loads the maps, switches to the Download Center, and starts downloading automatically.
6. Or paste a collection URL/ID and use the normal Inspect / Download buttons.

The app uses `pywebview` for its app-owned osu!collector browser window and Pillow to render beatmap cover art. On Windows, the browser uses Microsoft Edge WebView2 Runtime; it may need to be installed separately on some systems. See [Microsoft's WebView2 Runtime](https://developer.microsoft.com/en-us/microsoft-edge/webview2/).

## Build the Windows executable yourself

On Windows with Python 3.10 or newer installed:

1. Double-click `build.bat`.
2. The script creates a local virtual environment and installs PyInstaller.
3. When it finishes, the standalone executable is in:

   ```text
   dist/ziads-osu-collection-downloader.exe
   ```

The build uses PyInstaller's one-file and windowed options, so the target computer does not need a separate Python installation. Windows may show its normal first-run security prompt for an unsigned executable.

## Using the downloaded files

The selected output folder contains:

- `<artist> - <title> [<beatmapset-id>].osz` for each beatmapset that was successfully downloaded and validated.
- `collection.db`, containing the collection name and available difficulty MD5 checksums.

For **osu!stable**, use a collection manager to import the generated `collection.db` and the downloaded beatmaps. For **osu!lazer**, use its import-from-previous-install workflow and select the folder containing the `.osz` files and `collection.db`.

The app does not modify an existing osu! installation or automatically merge with an existing `collection.db`.

## Project layout

```text
.
├── app.py                         # Tkinter desktop interface
├── core.py                        # Collection, download, validation, and DB logic
├── assets/
│   ├── osu-collect.ico            # Windows executable icon
│   ├── osu-collect.png            # App artwork
│   └── ui-preview.png             # Screenshot used above
├── tests/
│   └── test_core.py               # Backend unit tests
├── .github/workflows/
│   └── build-windows.yml          # Windows executable build
├── build.bat                      # Local Windows EXE build
└── run.bat                        # Run from source on Windows
```

## Development and tests

Run the backend unit tests with:

```bash
python -m unittest discover -s tests -v
```

Start the desktop app with:

```bash
python app.py
```

## Current limitations

This release focuses on browsing the maps in a chosen osu!collector collection and downloading them. It does not implement global osu! beatmap search or osu! account login. Per-difficulty stars, BPM, length, and mods are displayed only when osu!collector includes those fields in its response; missing fields are shown as unavailable rather than estimated. Saved-map toggles are stored locally in the app configuration and do not modify an osu! account or an existing osu! collection.

Beatmap downloads rely on third-party public mirrors. Their availability, URL formats, rate limits, and video support may change independently of this project. Mirror fallback is attempted when a configured host fails.

## License and attribution

This independent GUI implementation is released under the MIT License; see [LICENSE](LICENSE). It is inspired by the collection workflow in [uwuclxdy/osu-collect](https://github.com/uwuclxdy/osu-collect). See [UPSTREAM-NOTICE.txt](UPSTREAM-NOTICE.txt) for attribution and clarification. The upstream project is dual-licensed under MIT OR Apache-2.0.

This application is not affiliated with or endorsed by osu!, ppy, osu!collector, or the maintainers of the upstream project.
