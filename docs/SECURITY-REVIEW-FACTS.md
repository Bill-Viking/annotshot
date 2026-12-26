# Annotshot 0.4.5 — security review

**Scope.** The source review below covers 0.4.5. The two sections on later changes are outside that review. The installer and certificate measurements come from the 0.4.2 release. Each release has its own installers and signatures.

## Changes in 0.4.7

With automatic copying on, the first edit after reopening a picture copies the whole screenshot unless the clipboard has changed since opening. Later edits refresh it while Annotshot still owns the copy.

With commands off, Annotshot still reads the JSON job file and creates a sibling result folder for the status or refusal receipt. Editing and screen capture require their respective switches.

- Local programs can invoke the app with `--agent` and one absolute JSON request path. The Windows Store manifest adds the `annotshot-agent.exe` execution alias. No service, listening port, model, API key or account is required by Annotshot.
- A probe reports version, package identity presence and feature switches. File inspection and editing require opt-in. Commands work on named PNG or editable files. Results persist beside the request and may include original pixels, previews, file paths and annotation text. Keep job folders private. The normal Recent expiry setting does not cover them.
- Interactive assistant capture also requires a separate opt-in. The person selects a window or an area, then approves the exact picture. Window previews and crops can reveal covered content. Crops from a display include visible overlaps. A crop saves only the selected pixels in both files. Window matching runs locally. No unattended capture mode is provided. An assistant that can drive a desktop should leave consent dialogs to the person.
- The optional skill files teach local clients how to use the executable. The settings apply to any caller under that user. They do not authenticate a particular client or constrain what another program can already read, copy or transmit. Assess the assistant and its provider separately.
- On Mac, a request started through Launch Services can use the file permissions you granted to Annotshot. Consider which folders Annotshot can read before turning on local commands.
- Setting `ANNOTSHOT_DISABLE_AGENTS=1` in the launching environment disables editing and capture in that process. A caller that can change its environment can omit it. Use operating system controls for enforceable deployment restrictions.

## Changes in 0.4.6

- With automatic copying on, edits can refresh the whole screenshot on the system clipboard while Annotshot still owns it. Copying selected marks in the editor also keeps an editable selection in memory. **Copy objects** shares just the selected marks. Other apps and clipboard history can read copied pictures.
- Recent can retain hidden work files containing pictures or edits after an interrupted write or removal. It checks file identity before recovery and leaves uncertain files alone. Keep the original folder intact when recovering work.
- The window self-check uses temporary preferences. Help reads the bundled manual and privacy page. Opening an allowed external link still hands it to the system browser.

## Reviewed version 0.4.5

Annotshot captures and annotates still screenshots and exports images, editable projects, Word documents and PowerPoint slides.

## Capture and background operation
Capture starts through a button, tray action or keyboard shortcut; source inspection found no startup or recurring capture.
By default, closing the window leaves the app and its capture key running on macOS and on Windows when a tray is available.
“Quit Annotshot” exits after checking unsaved work; disabling keep-running restores quit-on-close.
The source and installer definitions contain no login-start registration.

## Pictures, files and clipboard
By default, selected captures are saved in full as PNG files in `Pictures/Annotshot/Recent` beneath the user's home folder, without consulting the redirected Pictures-folder setting.
Windows builds with package identity instead use `Captures/Recent` beneath Qt's app-data location.
Editing a retained capture creates a separate editable project containing a base image and annotations, and later edits autosave into that project.
Automatic pruning removes only unedited captures beyond the chosen number (12 unless changed); edited captures can remain indefinitely.
Turning retention off leaves existing files in place; Recent's Delete and Clear remove both the capture and its editable project.
By default, each capture is also copied to the clipboard; this option can be disabled.
Settings store preferences and paths, and the app provides no encryption layer for its files.
Exports go to selected destinations; project and Office saves create temporary files beside their destinations.
Live macOS window capture also creates a temporary PNG in a temporary directory.
The bundled app's `--check` self-check can write a local `check.txt` verdict or traceback beside the executable, or in app data for Windows builds with package identity.

## Network and updates
Source inspection found no network-client imports, automatic updater, usage reporting or remote crash reporting.
Send feedback shows a box with our address and two lines naming the Annotshot version and your system. Annotshot sends nothing. Write an email asks your system to open your mail program with the address, a subject and those two lines filled in; you read and send the message yourself. Open on GitHub (the manual, the privacy page) and the project link in About open public web pages through the system handler without attaching screenshots.
Clicked links in the bundled manual also use the system handler, and Show in folder passes the local capture-folder path.
Runtime network traffic from dependencies and external handlers has not been tested here.

## Permissions and opened files
The app contains no administrator-elevation request and requests Screen Recording permission on macOS.
Assistant window capture uses the bundled libAnnotshotWindow.dylib with ScreenCaptureKit on macOS 14 or later. On Windows it checks for a responsive window with a no-op message before requesting a draw into a memory bitmap with PrintWindow. Neither path substitutes a display crop when the window cannot be read. The person can choose a visible area separately.
Its macOS helpers capture windows, open permission settings, check permission in a child process and restart the app through a shell helper.
Editable projects are ZIP files whose named JSON and PNG contents are read without extracting files to disk.
The loader imposes no archive-size, decompressed-member-size, image-dimension or item-count limits.

## Windows installation
The x64 MSI installs for all users in Program Files and adds machine-wide file associations and a Start-menu shortcut.
The setup EXE defaults to a per-user installation and offers an all-user scope choice.
Ordinary Windows app startup also registers its editable file types in the current user's registry.
The [0.4.2 release run](https://github.com/Bill-Viking/annotshot/actions/runs/43767734773) reported a successful MSI install as SYSTEM in session 0, app self-check and removal, with file hashes, registry and shortcut checks.
That proof used `msiexec /i "<MSI>" /qn` and `msiexec /x "<ProductCode>" /qn`, with additional no-restart and logging options.

## Signatures and licences
The same release run reported successful signing of the setup EXE and MSI and zero signature-check errors on 16 app files.
The downloaded installers have RSA 3072-bit signer keys and RSA 4096-bit chain keys.
The signer certificate is valid for three days, from 2026-11-14 13:16 to 2026-11-17 13:16 UTC.
The setup EXE's uninstaller has no configured signing or signature-verification step; its actual signature status has not been checked.
Annotshot's licence is MIT, and About provides a local third-party notices viewer.

## Not tested
The Apps & Features listing, installation on a company-managed device and the MSI proof's deliberate failure cases have not been tested.
Whether Windows shows or stops showing a download warning, and whether certificate subjects or usage identifiers remain stable across releases, have not been tested.
Hostile-file resistance, clipboard-history behavior and operation with all users logged off have not been verified by this review.
