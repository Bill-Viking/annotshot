<p align="center"><img src="docs/icon.svg" width="96" alt="Annotshot icon"></p>

# Annotshot

Take a screenshot, point to a number and ask a question right on the chart. Paste the whole picture into a message. Find it later by searching **Recent** for words you added with **Text** or **Callout**.

[Mac and Linux guide](docs/MAC-AND-LINUX.md) · [Windows guide](docs/QUICK-GUIDE.md) · [User manual](docs/USER-MANUAL.md) · [Privacy](docs/PRIVACY.md)

## New in 0.4.7

- **Make room for notes.** Draw past an edge and **Expand canvas…** lights up. Check the suggested margins and add space without shrinking the picture.
- **Show a detail.** Choose **Magnify** and drag around a number. Keep the **3×** close-up or choose **1×** through **10×** under **Magnification**. Move the close-up wherever it reads best.
- **Ask your assistant to mark a report.** [Try the sample chart](docs/MAC-AND-LINUX.md#try-the-sample-chart) with screenshot requests off. Open the editable result to move the box or change the question.

Annotshot works offline without an account. Both assistant settings start off. Local commands let other programs on your computer work with picture files. New screenshot requests need a separate switch and your approval for each picture. Your assistant may send pictures and notes to its provider. [Set up an assistant](docs/USER-MANUAL.md#work-with-a-local-ai-assistant).

## Download the app

<p>
<a href="https://github.com/Bill-Viking/annotshot/releases/download/v0.4.7/Annotshot-0.4.7-setup.exe"><img src="https://img.shields.io/badge/Download%20for-Windows-2563EB?style=for-the-badge" alt="Download for Windows"></a>
<a href="https://github.com/Bill-Viking/annotshot/releases/download/v0.4.7/Annotshot-0.4.7-macos.zip"><img src="https://img.shields.io/badge/Download%20for-macOS-2563EB?style=for-the-badge" alt="Download for macOS"></a>
<a href="https://github.com/Bill-Viking/annotshot/releases/download/v0.4.7/Annotshot-0.4.7-linux.zip"><img src="https://img.shields.io/badge/Download%20for-Linux-2563EB?style=for-the-badge" alt="Download for Linux"></a>
</p>

Version 0.4.7 · [Windows installer](#windows-10-and-11) · [Mac with Apple silicon](#macos) · [Linux with X11](#linux) · [Updating](#updating-to-a-new-version)

The buttons download the app. **Code → Download ZIP** downloads the source code.

![Annotshot with a text box, an arrow, a highlight and a pen stroke](docs/screenshot.png)

## Install

### Windows (10 and 11)

For your own computer, choose the installer or the zip; for central deployment, see the MSI section below. The installer is the usual one: it puts Annotshot in the Start menu and registers the `.annotshot` file type. The zip needs no installing: the folder runs wherever you put it.

#### The installer — five steps

1. **Download:** click **Download for Windows** above. `Annotshot-0.4.7-setup.exe` appears in your Downloads folder.
2. **Run it:** open Downloads and double-click `Annotshot-0.4.7-setup.exe`. Windows may show a blue box, **Windows protected your PC**, because Annotshot’s publisher is new, even though the files are digitally signed to confirm who published them: if it appears, click **More info**, then **Run anyway**.

   <!-- picture: docs/windows-protected.png is captured on a Windows computer; when it exists, insert this line here: ![Windows protected your PC — click More info, then Run anyway](docs/windows-protected.png) -->
3. **Next:** if it asks whether to install for you only or for all users, click **Install for me only** (no administrator is needed). Accept the licence and click **Next**.
4. **Pick a folder:** keep the folder it suggests (your own `AppData\Local\Programs\Annotshot`) or click **Browse…** and pick another, then **Next**. Tick **Create a desktop shortcut** if you want one, click **Next**, then **Install**, then **Finish**.
5. **Start it:** Annotshot is in the Start menu — press the Windows key, type `Annotshot` and press Enter.

#### The zip — three steps

1. **Download:** [`Annotshot-0.4.7-windows.zip`](https://github.com/Bill-Viking/annotshot/releases/download/v0.4.7/Annotshot-0.4.7-windows.zip) appears in your Downloads folder.
2. **Unzip:** open Downloads, right-click `Annotshot-0.4.7-windows.zip`, choose **Extract All…**, then click **Extract**. A folder named `Annotshot-0.4.7-windows` opens, and inside it is a folder named `Annotshot`. That `Annotshot` folder is the app — keep it whole, and move it anywhere you like (for example into `C:\Program Files` or onto `D:\`).
3. **Start it:** open the `Annotshot` folder and double-click **Annotshot.exe** (the blue A). Windows may show a blue box, **Windows protected your PC**, because Annotshot’s publisher is new, even though the files are digitally signed to confirm who published them: if it appears, click **More info**, then **Run anyway**.

   <!-- picture: docs/windows-protected.png is captured on a Windows computer; when it exists, insert this line here: ![Windows protected your PC — click More info, then Run anyway](docs/windows-protected.png) -->

To start it from the Start menu next time: right-click **Annotshot.exe** → **Pin to Start**.

#### For IT departments: the MSI

`Annotshot-0.4.7.msi` is a Windows Installer package for IT departments that install software centrally. It installs into **Program Files** for all users of the computer and registers the `.annotshot` file type for the whole machine. It is digitally signed, like the other Windows downloads.

If you are installing for yourself, use `Annotshot-0.4.7-setup.exe` above.

Download the MSI from the repository’s **Releases** page. The commands below install or remove Annotshot without showing an installer window. Silent installation was tested under the Windows SYSTEM account. Run each command from the folder containing the MSI.

**Install:**

```
msiexec /i Annotshot-0.4.7.msi /qn
```

**Remove:**

```
msiexec /x Annotshot-0.4.7.msi /qn
```

### macOS

1. On a Mac with Apple silicon (M1 or newer), open `Annotshot-0.4.7-macos.zip` in Downloads. Drag **Annotshot.app** into **Applications**.
2. Open it from **Applications**. The app has an ad hoc signature and has not been notarized by Apple. If macOS cannot verify the developer, check that you trust the download before following [Apple’s Open Anyway instructions](https://support.apple.com/en-us/102445). Stop if macOS reports damage or malware.
3. Click **Capture**. If prompted, allow Annotshot in **System Settings → Privacy & Security → Screen & System Audio Recording**. Quit and reopen Annotshot if asked.

**Already enabled, but capture fails or shows only wallpaper?** Quit Annotshot. In that list select Annotshot and click **−** to remove its permission entry. Click **+**, press **Command+Shift+G**, paste `/Applications/Annotshot.app` and press **Return**. Click **Open**, switch it on and launch Annotshot from **Applications**. [Step-by-step Mac help](docs/MAC-AND-LINUX.md#mac).

### Linux

1. Extract `Annotshot-0.4.7-linux.zip` into a fresh folder. Keep the files inside **Annotshot** together.
2. Open a terminal inside **Annotshot** and run `./Annotshot`. If you see “Permission denied”, run `chmod +x ./Annotshot` once and try again.
3. Use **X11 (Xorg)** for screen capture. On Wayland the result can be blank. You can still open an editable project or ask your assistant to mark a saved PNG. [Linux help and limitations](docs/MAC-AND-LINUX.md#linux).

Linux testing so far covers automated checks on Ubuntu. If startup fails with a missing `libxcb-cursor.so.0`, the Debian and Ubuntu package is `libxcb-cursor0`.

### After installing

- **Windows:** the installer registers the `.annotshot` file type, so a double-click on a saved file opens Annotshot. With the zip, start Annotshot once before you double-click a saved `.annotshot` file; it registers the file type each time it starts. If Windows still asks **How do you want to open this file?** or opens another program, right-click the file, choose **Open with**, then **Choose another app**, pick **Annotshot**, tick **Always use this app to open .annotshot files**, and click **OK**. On a computer managed by an organisation, apps that are not signed may be blocked: if the blue box shows no **Run anyway**, or **Annotshot.exe** will not start, the computer's administrator has to allow it.
- **macOS** — Open a saved `.annotshot` file from Finder after moving the app into **Applications**.
- **Linux** — Use **Open a saved file…** in the welcome window or **Open…** in the editor.

### Updating to a new version

- **Microsoft Store** — Save your work and close the Annotshot window. If Annotshot is still running, right-click its icon near the clock (check hidden icons) and choose **Quit & Open Microsoft Store**. On older versions, choose **Quit Annotshot**. Once Annotshot has quit, open the Store if needed and select **Update** on the Annotshot page if offered. If the Store says the app is in use, quit Annotshot and select **Retry**.
- **Windows, the installer:** close Annotshot, download the new `Annotshot-<version>-setup.exe` and run it: it replaces the old copy in place, in the same folder, and keeps your settings.
- **Windows ZIP** — Quit Annotshot. Extract the new ZIP to a separate folder and start the new copy once to register it for saved projects.
- **Windows MSI** — Test the upgrade with your deployment settings before rolling it out.
- **macOS** — Quit Annotshot with **Command+Q**. Drag the new app into **Applications**, choose **Replace** and open it from there. If capture fails, [refresh the permission entry](docs/MAC-AND-LINUX.md#seeing-only-wallpaper-after-an-update).
- **Linux** — Quit Annotshot and extract the new ZIP to a fresh folder. Run `./Annotshot` inside the new **Annotshot** folder.

If you use an assistant, open **Settings → AI assistants**. Choose **Update** if offered, then **Test connection**. Start a fresh chat.

### Removing Annotshot

Uninstalling Annotshot leaves assistant skills in place. First open **Settings… → AI assistants** and choose **Remove** for each assistant you set up. If the app is already gone, remove only the `annotshot` skill from each assistant’s personal skills. Keep a copy of any instructions you edited. Start a fresh chat afterwards.

- **Windows, the installer:** open **Settings → Apps**, find **Annotshot**, and click **Uninstall**. Your pictures and `.annotshot` files stay where you saved them.
- **Windows, the zip:** delete the `Annotshot` folder.
- **macOS:** drag **Annotshot.app** from **Applications** to the Bin.
- **Linux:** delete the `Annotshot` folder.

## Your first screenshot

1. Click **Capture** at the bottom of the welcome window. Drag around the area you want. On Windows and Mac you can also click a highlighted window. On Linux a click captures the whole screen.
2. Choose **Text**. Click to type or drag to set the starting width. Click away to fit the box around your words. **Callout** works the same way. After you draw an arrow, Annotshot returns to **Select**. Move the arrow or change its head right away.
3. Switch to your message and paste with **Ctrl+V** (**Command+V** on Mac). Automatic copying starts on. If you copied something else, choose **Copy image** first.

Use **Save…** to keep an editable project or share a PNG, a Word page or a PowerPoint slide. An editable file contains the original picture beneath the marks. Check the whole picture before sending it.

[Mac and Linux examples](docs/MAC-AND-LINUX.md#mark-up-a-picture) · [Illustrated Windows guide](docs/QUICK-GUIDE.md) · [Compare screenshot apps](docs/COMPARISON.md)

## How to build

For a Mac source run on macOS 14 or later, run `python packaging/build-window.py` with the Xcode command line tools to enable isolated window capture for assistants. Building the app bundle runs this step automatically.

- **Windows, by hand:** in Windows PowerShell, from the repository folder, with
  the virtual environment from **For developers** below plus
  `pip install pyinstaller==6.22.3`:

  ```
  powershell -ExecutionPolicy Bypass -File packaging\build-win.ps1
  ```

  It builds `dist\Annotshot\`, runs the program's headless self-check,
  builds the installer `dist\Annotshot-<version>-setup.exe` when Inno Setup 6
  is installed (it says so in one line when it is not), and writes
  `dist\Annotshot-<version>-windows.zip`.
- **All three systems:** the GitHub Actions workflow
  [`.github/workflows/release.yml`](.github/workflows/release.yml) builds,
  tests and zips Windows, macOS and Linux, and builds the Windows installer
  from `packaging/annotshot.iss` (installed, checked and uninstalled again on
  the runner). Push a tag `v<version>` (matching `annotshot/__init__.py`) and
  it attaches `Annotshot-<version>-setup.exe`, `Annotshot-<version>.msi`,
  `Annotshot-<version>-windows.zip`,
  `Annotshot-<version>-macos.zip` and `Annotshot-<version>-linux.zip` to that
  release; run it by hand from the **Actions** tab for a dry run.
- **Tests:** `python -m pytest -q` (they run offscreen; no window opens).
- **Self-check:** `python -m annotshot --check` saves a small Word and
  PowerPoint file in a scratch folder, re-opens both, and ends with
  `Annotshot <version> OK`.

## Found a bug? Have an idea?

[Report a bug](https://github.com/Bill-Viking/annotshot/issues/new?template=bug.yml) and tell us what happened.
[Suggest an improvement](https://github.com/Bill-Viking/annotshot/issues/new?template=idea.yml) and tell us what would make Annotshot easier to use.
<!-- Feedback email: add a feedback email here when a mailbox exists. -->

## Licence

Annotshot is MIT-licensed: see [LICENSE](LICENSE). It uses Qt for Python and
Qt 6 under the LGPL v3, and python-docx, python-pptx and their helpers under
their own licences, listed in [THIRD-PARTY-NOTICES.md](THIRD-PARTY-NOTICES.md).
Its pixel font, VT323, is under the SIL Open Font License 1.1. The licence texts
travel inside the app's folder too: a `licenses` folder with the GNU texts and
the font's licence, plus `LICENSE` and `THIRD-PARTY-NOTICES.md`, in every download.

## For developers

### From the source code (any system with Python 3.12)

1. Download this repository (**Code → Download ZIP**, then unzip it) or clone it.
2. Open a terminal in the repository folder and make a virtual environment with
   Qt for Python and the Word / PowerPoint libraries:

   ```
   python -m venv .venv
   .venv/bin/pip install PySide6-Essentials==6.12.0 python-docx==1.2.0 python-pptx==1.0.2 pytest
   ```

   On Windows: `.venv\Scripts\pip install PySide6-Essentials==6.12.0 python-docx==1.2.0 python-pptx==1.0.2 pytest`
   (`pytest` is only for running the tests.)
3. Start the app:

   ```
   .venv/bin/python -m annotshot
   ```

   On Windows: `.venv\Scripts\python -m annotshot`, or double-click
   `Annotshot.cmd` once the virtual environment exists.
