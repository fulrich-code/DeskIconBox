# DeskIconBox

![DeskIconBox screenshot](docs/screenshot.png)

DeskIconBox organizes files, folders, and shortcuts into translucent **boxes** on the Windows desktop. Built with Python and PySide6 (Qt 6).

## Features
- Frameless, translucent boxes that stay behind other windows and do not appear on the taskbar
- Title bar: drag to move, **double-click to collapse/expand**
- Resize from all edges and corners
- Drop files, folders, and shortcuts from your desktop or the Public Desktop into a box to move them into that box. Removing an item from the box, or deleting the box, puts those items back on the desktop
- Files, folders, and shortcuts dragged in from anywhere else are **linked only**; the originals stay where they are
- Stored items are kept in %APPDATA%\DeskIconBox\items\<box_id>\. If a program recreates a stored shortcut on the desktop, DeskIconBox moves it back into the box
- Drag an item out of a box onto the desktop to remove it from the box: stored items return to the desktop, and linked items are only removed from the box
- Rename an item by right-clicking it and choosing **Rename**, or select it and press **F2**. This renames stored files while keeping their extension; for linked items, only the name shown in the box changes
- Missing items are **repaired automatically** when DeskIconBox finds the file again, for example after a program update recreates a shortcut. It checks at startup and every minute; you can also right-click a missing item and choose **Find file…**
- Native Windows icons, clear labels (white text with a dark outline, up to two lines); double-click/Enter opens an item, Delete removes it from the box
- Drag items between boxes (moves them; hold **Ctrl** to copy)
- Right-click: new box, rename, add files/folder, sort, color, transparency, icon and text size, delete
- Tray icon: new box, show all, collapse/expand all, lock, snap to grid, start with Windows, exit
- Everything is saved automatically in a JSON file: %APPDATA%\DeskIconBox\deskiconbox.json
- Only one running instance at a time

## Installation
Requires Python 3.10+ (tested with 3.12) if you run from source.

    python -m pip install --user -r requirements.txt

(or double-click install.bat)

## Run
Run python main.py in this folder, or double-click dist\DeskIconBox.exe after building it.
Exit using the tray icon, or right-click a box → *Exit DeskIconBox*.

## Standalone .exe
dist\DeskIconBox.exe is a single file that runs without Python installed. You can copy it anywhere.
*Start with Windows* in the tray menu points to the exe file.

To build or rebuild (e.g. after code changes): double-click build.bat. It installs PyInstaller, creates the icon,
builds dist\DeskIconBox.exe, and then runs a self-test.
Self-test: dist\DeskIconBox.exe --selftest (exit code 0 = OK; the result is written to the log).

Note:
- The exe is not code-signed, so Windows SmartScreen or antivirus software may warn you the first time
  ("More info" → "Run anyway").
- A single-file exe unpacks itself every time it starts, so startup takes a few seconds.

## Tests
    python smoke_test.py
    python drop_test.py
    python main.py --selftest

## Troubleshooting
All drag-and-drop events and errors are logged in %APPDATA%\DeskIconBox\deskiconbox.log.
Do **not** start the program as administrator: Windows will block drag and drop from File Explorer and the desktop.

## Known limitations
- The boxes do not sit behind the desktop icons, and **Win+D / "Show desktop"** hides them.
  Tray icon → *Show all boxes* brings them back. *Pin to desktop* in the tray menu is an
  experimental feature that can cause graphics glitches – turn it off again if it causes problems.
- No automatic sorting of desktop icons, "quick hide", or pages/tabs.
