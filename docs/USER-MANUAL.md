# Annotshot user manual

For Annotshot 0.4.7

## Your first screenshot

1. Click **Capture**. Drag over the part of the screen you want and release.
2. Choose **Text**. Click where you want the note, or drag to set its starting width. Type your note and click away. The box fits the words.
3. Switch to your message and choose **Paste**. With the default settings, the whole marked screenshot is ready.

If you turned off automatic copying or copied something else, choose **Copy image** before pasting.

To send an attachment, click **Save…**, choose **PNG image**, and save it in a folder you can find. Attach that file to your message.

## What Annotshot is

Annotshot takes screenshots. You can add text, arrows and shapes, then copy the marked picture or save it as a file. Save an editable `.annotshot` file if you want to change the marks later.

By default, Annotshot keeps screenshots in **Recent captures**.

Annotshot is made by Bill Moldestad.

## Install and start

Go to [Annotshot releases on GitHub](https://github.com/Bill-Viking/annotshot/releases) and choose the download for your system.

### Windows (10 and 11)

For your own Windows computer, choose the installer or the zip. For a central installation, see **For IT departments: the MSI** below.

#### The installer

1. From **Releases**, download the Windows installer (the file ending in `-setup.exe`).
2. Open the downloaded file and follow the installer.
3. Open Annotshot. If needed, search the Start menu for `Annotshot`.

#### The zip

1. From **Releases**, choose the Windows zip.
2. Extract the whole zip into a folder.
3. Open **Annotshot.exe** from the extracted folder. Keep the files together.

#### For IT departments: the MSI

The MSI is for IT departments. It is set up to install Annotshot in **Program Files** for all users and register editable files for the machine. The Windows installer and MSI have been signed in each completed release run since 0.4.1.

For a personal installation, use the Windows installer above.

For a silent install or removal, download the MSI from **Releases**. Run the matching command from its folder, using the name of the MSI you downloaded.

**Install:**

```
msiexec /i Annotshot-0.4.7.msi /qn
```

**Remove:**

```
msiexec /x Annotshot-0.4.7.msi /qn
```

### macOS

1. On a Mac with Apple silicon (M1 or newer), download the macOS ZIP from **Releases**.
2. Double-click the ZIP in Downloads and drag **Annotshot.app** to **Applications**. The app has an ad hoc signature and has not been notarized by Apple. If macOS cannot verify the developer, check the source before using **Open Anyway** in **System Settings → Privacy & Security**. Proceed only if you trust the download. Stop if macOS reports damage or malware.
3. Open **Annotshot** from **Applications** and click **Capture**. If Annotshot asks for screen recording permission, click **Open System Settings** and turn on screen recording for Annotshot.

   **Capture still fails or shows only wallpaper?** If Annotshot is already on the list and capture is still blocked, remove it from the list, add **Annotshot** again from **Applications**, and switch it on.

   1. In **System Settings → Privacy & Security → Screen & System Audio Recording**, select Annotshot and click **−**. This removes its permission entry.
   2. Click **+**. In the file chooser, press **Command+Shift+G**, paste `/Applications/Annotshot.app` and press **Return**.
   3. Click **Open** and switch Annotshot on. If capture is still blocked, click **Capture** and choose **Restart Annotshot** when offered.

### Linux

1. From **Releases**, choose the Linux ZIP.
2. Extract the ZIP into a fresh folder and keep the files together.
3. Start **Annotshot** from the extracted **Annotshot** folder. In a terminal inside that folder, run `./Annotshot`. If permission is denied, run `chmod +x ./Annotshot` once and try again.

Use X11 (Xorg) for screen capture. Capture can be blank on Wayland. You can still open saved projects and use the assistant with a saved PNG. Linux testing so far covers automated checks on Ubuntu.

When you open Annotshot on its own, look for **Capture** at the bottom of the welcome window.

### After installing

- **Windows:** If you use the zip, start Annotshot once before trying to open a saved file from File Explorer. If your organisation blocks the app, ask your IT team.
- **macOS:** If **Capture** asks for permission, follow the screen recording steps above.
- **Any system:** To open an editable file, click **Open a saved file…** in the welcome window and choose the `.annotshot` file.

### Updating to a new version

- **Microsoft Store** — Save your work and close the Annotshot window. If it stays open, finish saving before continuing. Look for the Annotshot icon near the clock, including the hidden icons. Right-click it and choose **Quit & Open Microsoft Store**. In earlier versions choose **Quit Annotshot**, then open Microsoft Store yourself. If Annotshot has already quit, go straight to the Store. Search for Annotshot and select **Update** if offered. If the Store says Annotshot is in use, quit it and select **Retry**.
- **Windows installer:** Close Annotshot and run the new installer.
- **Windows zip:** Close Annotshot, extract the new zip to a separate folder, and start the new copy.
- **Windows MSI:** An MSI upgrade over an installed copy passed on a Windows machine on 16 November 2026.
- **macOS:** Choose **Quit Annotshot** (Command+Q). Closing the window can leave Annotshot running. Drag the new **Annotshot.app** into **Applications**, choose **Replace**, then open it from **Applications**. If capture fails after an update, the new copy may need permission again. If Annotshot is already enabled in the screen recording list, remove it, add it again from **Applications**, and switch it on.
- **Linux:** Close Annotshot and extract the new zip to a separate folder.

### Removing Annotshot

Before removing Annotshot, keep a copy of any pictures and editable files you want outside the app folder.

Uninstalling Annotshot leaves assistant skills in place. First open **Settings… → AI assistants** and choose **Remove** for each assistant you set up. If you already uninstalled the app, remove only the `annotshot` skill from each assistant’s personal skills. Keep a copy of any instructions you edited. Start a fresh chat afterwards.

- **Windows installer:** Find Annotshot in Windows settings and choose the uninstall option.
- **Windows zip or Linux:** Remove the extracted app folder.
- **macOS:** Move **Annotshot.app** from **Applications** to the Bin.

## Privacy

Annotshot captures and edits pictures on your computer. By default, it keeps each capture in **Recent captures** and copies it to the clipboard. You can turn either option off in **Settings… → Capture**. Hiding **Recent captures** only hides the pane. Setting **Captures to keep** to **Off** stops new captures from being kept and leaves earlier ones in place. Send feedback shows our address and version details. It sends nothing.

[How it stays private](https://github.com/Bill-Viking/annotshot/blob/main/docs/PRIVACY.md)

## The opening window

When you open Annotshot on its own, you can take a screenshot, click one of up to four recent captures, or click **Open a saved file…**. If you open Annotshot for the first time with no saved settings or captures, use **Captures to keep** to choose how many screenshots to keep.

On Windows and Mac, **Area**, **Window** and **Whole screen** let you choose what to capture. **Timer** sets a delay for live capture. The key button beside **Capture** lets you try, change or turn off **Capture from anywhere**.

Click the key button beside **Capture** and choose **Try this key**. Wait for Annotshot to minimize, then press the capture key. This try takes no screenshot.

If Annotshot receives the press, it reopens and says “Annotshot received your key”. If it receives no press within ten seconds, it reopens and says “No press received”. To try another key, choose **Change key**.

## Closing and quitting

**Keep Annotshot running when its window is closed** is on in Settings → Capture. Closing the window keeps your edits, returns to welcome, and hides the window. A registered capture key stays active while the window is closed. A capture brings back the editor. Cancelling with Esc leaves a hidden window hidden.

On macOS, click Annotshot in the Dock to reopen welcome. On Windows, the Annotshot tray icon offers **Capture**, **Open Annotshot**, and **Quit Annotshot**. The Microsoft Store edition also offers **Quit & Open Microsoft Store**. The tray lists the key only when it is registered for capture. Clicking the icon reopens the window. The first hide shows a message explaining that Annotshot is still running. If the tray is unavailable, closing quits.

**Quit Annotshot** (Command+Q on macOS) closes the app. Turn off **Keep Annotshot running when its window is closed** to quit when closing the window.

If Annotshot cannot keep your last changes to a picture when you close its window or quit (a full disk, or a folder that is gone), it stays open and asks: **Save a copy…** somewhere else, **Discard changes**, or **Cancel** to go on working.

## Capture options

1. Click **Capture** in the opening window or editor, or press **Ctrl+N** (Command+N on a Mac). In the opening window, you can also press **Return** or **Space** to start a capture when **Capture** has focus.
2. On Windows and Mac, the capture bar appears on the screen with your pointer.
3. In live capture, drag to choose an area, or click a window when one is available. Choose **Area** or **Window** to limit the choice to that gesture. Click the selected choice again to use either gesture. **Whole screen** captures the screen with the bar.
4. To reuse your last area, look for **Same area** on the capture bar. It appears when the area still fits on the same screen. Hover over it to preview the area, then click to capture it. No key or double-click takes the last area.
5. **Wait after pick** delays a live shot by **3 s**, **5 s** or **10 s** after you finish the pick; **Off** takes it straight away. A countdown appears in the bar. **Esc**, a right-click, or **Cancel** cancels, including during the countdown.

Click **Freeze now** to hold the screen still while you choose.

- **Area** — Drag over the part you want and release. A click takes the whole screen. On Windows, clicking an available window takes just that window.
- **Window** — Click the window you want.
- **Whole screen** — Click the screen you want.

**Wait after pick** is unavailable while the screen is frozen. Click **Go live** when available to use live capture with your previous delay.

Annotshot remembers the wait and whether you froze the screen. Each capture stays on one screen.

On **Linux**, capture keeps the frozen screen and has no capture bar: drag an area or click for the whole screen. Esc or a right-click cancels.


## The editor, row by row

The Annotshot window opens in the middle of your screen at a moderate size, never full screen, and it remembers the size you leave it at. After a capture it grows to fit the picture, up to 80 % of your screen. If you maximize the editor, it stays maximized through your next capture, and closing the picture returns you to Welcome. The whole picture stays in view as you resize the window: drag the window larger to see it larger, up to 200 %, or smaller to see it smaller.

The bottom of the window shows the picture's size in pixels and a zoom button. It reads **Fit** while the picture follows the window. Click it for **Fit**, **100 %**, **200 %**, **Zoom in** or **Zoom out**. Once you choose a zoom, it stays the same when you resize the window. Choose **Fit** to follow the window again. Fit uses 100 % when the picture already fits. Hold **Ctrl** and turn the mouse wheel to zoom. See **Keyboard shortcuts** for zoom keys. Zoom changes only your view.

### Row 1: the picture

These are the default editor shortcuts. On a Mac, use **Command** wherever the table says **Ctrl**. To see your current shortcuts, right-click the picture and choose **Help**.

| Button | What it does | Shortcut |
|---|---|---|
| **Capture** | Starts a new screenshot. Drag to choose an area, or click an available window on Windows or Mac. | Ctrl+N |
| **Open…** | Opens an Annotshot editable file (`.annotshot`) so you can keep editing it. | Ctrl+O |
| **Save…** | Choose a picture, a Word document, a PowerPoint slide or an editable `.annotshot` file. See **Saving** for what the two shortcuts do. | Ctrl+S, Ctrl+Shift+S |
| **Copy image** | Copies the whole picture with all your marks, even when an object is selected. | Ctrl+C unless copying text |
| **Recent** | Shows or hides **Recent captures**. | — |
| **Close picture** | Closes the current picture and returns to the welcome window. | Ctrl+W |
| **Undo** | Takes back the last change. Hover over it to see which change. | Ctrl+Z |
| **Redo** | Puts it back again. | Ctrl+Y or Ctrl+Shift+Z |
| **Settings…** (the gear) | Opens the settings: your own shortcuts, the capture key that works from anywhere, quick capture, and the theme. See "Settings" below. | Ctrl+, (Comma) |

### Row 2: the tools and the object buttons

The tools come first: **Select, Text, Callout, Rect, Ellipse, Arrow, Highlight, Pen, Magnify, Crop**. Next come the buttons for your selection: **Duplicate**, **Front**, **Back** and **Delete**.

**Duplicate, Front, Back and Delete show their word beside the icon when there is room.** Undo, Redo and Settings… show an icon; hover over a button to see its name and current shortcut. **Copy image** and **Close picture** keep their words as the window narrows; other labels can become icons, and both bars wrap onto more lines.

After you place a shape or finish a pen stroke, Annotshot returns to **Select**. The new mark stays selected. Drag it to move it, or change **Head** from **None** to **Filled** or **Open** to turn a line into an arrow. Choose the tool again to make another mark. With **Text** and **Callout**, start typing immediately. Press **Esc** to finish typing. Crop returns to **Select**. Choosing a drawing tool clears the selection and shows that tool’s starting values in the property strip.

### Row 3: the property strip

The strip names what you are changing: for example, **New arrows**, **This arrow**, **3 arrows** or **3 objects**. It uses two rows when they fit and adds whole rows when the window is narrow. Only controls that apply are shown. A control changes every selected object that has that property. **Head**, **Head size** and **Both ends** appear only for arrows.

By default, drawing tools remember your settings when you reopen Annotshot. When you place unfilled **Text** or **Callout** with black or white text, Annotshot chooses whichever of those two colors reads better against the picture under the first line. With nothing selected, the strip sets the active tool's starting values (Select and Crop show a plain instruction with no style controls). In Settings → Look, turn off **Start each tool with the settings I used last** to start from factory values, or click **Reset to factory settings** to clear the saved tool values. With that setting off, a starting value you choose applies to the next object only.

## The tools

- **Select**: click an object to select it, drag it to move it, and pull one of its eight square handles to resize it. An arrow has two handles, one at each end. Drag across empty picture to select several objects; Ctrl+click adds or removes one.
- **Text** — Click to start typing or drag to set the starting width. The box grows taller as you type. When you change the words, click away or press **Escape** to fit the box around them. The font size, line breaks and padding stay the same. To leave extra space, drag a handle after typing. With **Text** active, click existing words to edit them. In **Select**, double-click them. The default text size is 32 pixels, with no border.
- **Callout** — Click or drag to place a speech bubble. Type your note and click away or press **Escape**. The bubble fits the words and its pointer stays on the same detail. To point somewhere else, select the callout and drag the small square at the tip. Moving the whole callout moves the pointer with it. The default is 32-pixel text with a 4-pixel red outline.
- **Rect**: drag to draw a rectangle (red outline, no fill to start).
- **Ellipse**: drag to draw an ellipse or circle.
- **Arrow**: drag from the tail to where the arrow should point. The head appears at the end where you let go. With an arrow selected, the strip's **Head** picks Filled, Open (two wings), None or Bar (a crossbar), **Head size** picks Small, Medium or Large (the head grows with the line's width too), and **Both ends** puts the same head at the tail as well.
- **Highlight**: drag a see-through yellow band over text, like a highlighter pen. The text underneath stays readable.
- **Pen**: draw freehand while holding the mouse button down.
- **Magnify** (M) puts a close-up beside a detail. Click a number or drag around it. Choose **Magnification** from **1×** (actual size) to **10×**. The starting setting is **3×**. You can choose it before drawing or change it on a selected magnifier. A higher setting shows less of the picture inside the same circle. The centre stays on the number. When you drag around a detail, the new close-up starts at the selected magnification, between 36 and 1,200 pixels across. For example, a 40-pixel detail at 10× needs a 400-pixel circle. If a circle crosses an edge, click **Expand canvas…** to make room. For a quick close-up at a specific spot, hold **Shift** and drag from the detail to that spot. Drag the close-up to move it. If the circles overlap when you zoom out, move them apart to see the connecting line again. Drag an edge handle to resize the close-up at the same magnification or the centre handle on the original to point elsewhere. The lens follows the picture and its ordinary marks. It ignores other magnifiers. Check the whole result before sharing. An editable file keeps the underlying picture and requires Annotshot 0.4.7 or later to show magnifiers. For older viewers, send a PNG.
- **Crop**: drag a box. The picture is cut down to that box, and your objects stay where they were on the picture. A crop never deletes an object: any part that now lies outside the picture stays, drawn faded, and you can still select it and drag it back in. The faded part is never in what you copy or save; the picture you get is exactly the cropped picture. Undo brings the full picture back.
- **Expand canvas…** adds space for notes without shrinking your picture. Right-click the picture and choose **Expand canvas…**. You can also find the button under **Crop** or under **Select** when nothing is selected. If a mark crosses an edge, the button glows until the mark fits. You can click it while the mark is selected. The preview suggests space on the sides that need it. Otherwise it starts with room above and below. Drag a handle or enter the extra pixels for each side. Choose white or dark margins. Check the preview for marks left outside an earlier crop. Those marks can come back into view, but cropped pixels stay gone. Click **Expand canvas**, then use Text or Callout in the new space. Undo removes the expansion in one step.

While you are drawing with any tool, a right-click cancels that drawing.

## The property strip, control by control

| Control | What it changes | Works on |
|---|---|---|
| **Font** | The typeface. The bundled **VT323** pixel font appears above your computer’s fonts when it is available. | Text box, callout |
| **Size** | The text size, in pixels (6 to 400). | Text box, callout |
| **Style** | **B** bold, *I* italic. | Text box, callout |
| **Align** | Left, center or right inside the box. | Text box, callout |
| **Text colour** | The color of the letters only. | Text box, callout |
| **Fill** | The background color inside the shape. Changing it never changes the text color. | Text box, callout, rectangle, ellipse, highlight (color only) |
| **No fill** (slashed square) | Makes the inside see-through. | Text box, callout, rectangle, ellipse |
| **Border** (**Line colour** for arrows and pens) | The outline or line color. | Text box, callout, rectangle, ellipse, arrow, pen stroke |
| **No border** (slashed square) | Removes the outline, including for the next shape when nothing is selected; hidden for arrows and pens. | Text box, callout, rectangle, ellipse |
| **Width** | How thick the outline or line is, in pixels (0 to 40). | Same as Border |
| **Line style** | Solid, Dashed, Long dash, Dotted or Dash-dot. | Rectangle, ellipse, arrow, pen stroke |
| **Opacity** | How see-through the whole object is, from 0% (invisible) to 100% (solid). | Every object |
| **Head** | Filled, Open, None or Bar. | Arrow |
| **Head size** | Small, Medium or Large. | Arrow |
| **Both ends** | A head at both ends. | Arrow |

Clicking a color opens a color picker. It has a transparency setting too, so you can make a fill half see-through. A highlight always keeps its own see-through level; Fill changes only its color. While typing, choosing a **Font** from its list or clicking the **Size** arrows lets you continue at the same place in the text.

## Undo while typing

While you are typing in a text box, **Undo** and **Redo** work on your typing, a few letters at a time. When you finish (click outside the box or press **Esc**), the whole edit becomes one step, and Undo takes back the whole edit at once.

Press **Esc** to stop typing. Press **Esc** again to clear the selection.

## Copy and paste marks

Choose **Select** and click a mark, or drag around several. Press **Command+C** then **Command+V** on a Mac (**Ctrl+C** then **Ctrl+V** on Windows or Linux). The pasted marks are selected. You can move them together or change each one independently. You can also open another picture in the same session and paste there.

While typing, those keys copy and paste words. To copy the text box itself, finish typing, choose **Select** and click the box. To copy the whole screenshot at any time, click **Copy image**.

With the normal Copy shortcut, pasting in another app gives you the whole screenshot with all its marks. To share just the selected marks, right-click one and choose **Copy objects**. That puts only those marks on the clipboard.

With automatic copying on, pasting marks into Annotshot puts the complete updated screenshot on the clipboard for other apps. You can still paste the same editable marks again in Annotshot, even after another capture. Clicking **Copy image** clears the editable copy.

## Duplicate, Front, Back, Delete

- **Duplicate** (Ctrl+D): makes a copy of the selected objects, a little down and to the right, on top of everything.
- **Front** (Ctrl+] (Right Bracket)): brings the selected objects in front of all the others.
- **Back** (Ctrl+[ (Left Bracket)): sends them behind all the others (but always above the screenshot itself).
- An arrow or pen stroke behind another object: click a part you can see to select it. It then shows faintly through the object in front, and you can drag it from there too. Choose **Front** to keep it on top.
- **Delete**: removes the selected objects. The default key is **Delete** on Windows and **Forward Delete** on a Mac.

All four can be undone. With nothing selected, these commands are unavailable and their hint says **Select an object first**. While you type, press the Delete key to edit your text or click **Delete** to remove the selected object.

## Close picture and the empty start

**Close picture** (Ctrl+W), after **Recent** and before **Undo** in the main bar, closes the picture and returns to the small welcome window. Kept captures and their edits stay in Recent captures.

## The right-click menu

Right-click the picture to copy it, save it, choose **Expand canvas…** or start another capture. The menu also has **Settings…**, **Help**, **Send feedback…**, **About Annotshot…** and **Quit Annotshot**. Right-click an object for **Copy objects**, **Paste**, **Duplicate**, **Front**, **Back** and **Delete**. While drawing a new object, right-click to cancel the drag.

## Recent captures

The **Recent captures** pane shows your screenshots newest first, with the time or date beneath each one. It starts on the right of the editor; you can also dock it on the left or along the bottom, or float it. You choose the count in **Captures to keep** in **Settings… → Capture**; it starts at 12. When Annotshot saves a new capture to **Recent captures**, it removes older unedited captures beyond your chosen count. Captures with saved edits can stay longer. Quick captures appear here too when keeping captures is on.

If an interrupted save leaves files that Annotshot cannot identify safely, automatic removal pauses. Older pictures can stay beyond your count. Open **Recent captures** and choose **Older captures kept** for details after a capture reports a cleanup problem. You can still delete individual pictures. Back up the folder before investigating recovery files. They may hold your only copy.

- Click a picture in **Recent captures** to reopen it with its saved marks. You can also select a thumbnail with the arrow keys and press **Return** to open it and work on the picture. While the thumbnail list has focus, pressing **Delete** leaves both the picture and its marks alone. A frame marks the picture you have open, and opening another kept picture brings its thumbnail into view when it is in the list.
- **Right-click** a picture for **Open**, **Save…**, **Show in folder**, **Delete** (removes the capture and your changes to it at once), and **Clear recent captures**. **Save…** saves the picture with its marks without opening it. Before **Clear recent captures** deletes anything, it shows how many captures you’ll remove, including those outside your search results.
- Each kept capture starts as a PNG in `Pictures/Annotshot/Recent` (the Store app uses `Captures/Recent` in app data). Its saved edits go in a `.annotshot` file beside it. To find these files, right-click the capture and choose **Show in folder**. To remove both, choose **Delete**. If you delete only the PNG yourself, the editable file can still open.
- Drag the pane by its title to the left, right or bottom of the window, or out of the window to float it; its **×** hides it when docked and returns it to the window when floating. Click **Recent** in the top bar to show or hide it, or right-click the picture and choose **Recent captures** to bring it back. Annotshot remembers where you left it.
- To stop keeping new captures, set **Captures to keep** to **Off** in **Settings… → Capture**; the pane still shows what is already there.

Use **Find annotations** to search the text saved with your **Text** and **Callout** marks. Uppercase and lowercase letters match. Words in the screenshot itself are outside the search. Clear the field to return to the usual thumbnail list, or press **Esc** in the field to clear it and return to the picture.

## Help and About

**Help** (press **F1**, or right-click the picture and choose **Help**) opens this manual inside Annotshot, with a **Keyboard shortcuts** table at the top that shows your keys as they are set now. **Open on GitHub** links to the manual. **Report a problem** shows the Send feedback box. The Help window stays open beside the editor while you work.

**About Annotshot…** shows the version, the publisher, the licence and a link to the project. A **Build** line appears when a build date is available. Open About from the picture’s right-click menu or the **About** tab in **Settings…**.

Use **Send feedback…** in About, Settings or the picture’s right-click menu to see our address and the version details to include. **Write an email** opens your mail program with them filled in.

## Saving

By default, Annotshot keeps each new screenshot in **Recent captures**. It saves your marks automatically after you pause. If you are typing, press **Escape** or click outside the text box to finish the edit. If Annotshot says it could not keep your changes, use **Save…** and choose **Annotshot editable** in another folder. If you try to leave the picture, you can save a copy, discard your changes or cancel. Cancel keeps the picture open with its undo history.

If **Captures to keep** is **Off**, choose **Save…** and **Annotshot editable** to keep a new capture editable. Later edits save to that file. When you open a `.annotshot` file, your edits save directly into the file you opened. Reopening a picture starts a new **Undo** history.

Click **Save…**, choose where to save, and pick a file type.

| Type | What you get |
|---|---|
| **PNG image** | The finished picture. The best choice for most uses. Sharp text, any see-through parts kept. |
| **JPEG image** | The finished picture in JPEG format. See-through parts become white. |
| **BMP image** | The finished picture, uncompressed. See-through parts become white. |
| **WebP image** | The finished picture in WebP format. |
| **Word document (.docx)** | The finished picture on page 1 of a Word document, centred. |
| **PowerPoint slide (.pptx)** | The finished picture on one PowerPoint slide, centred. |
| **Annotshot editable (.annotshot)** | Your work, kept editable. |

**What "editable" means:** a PNG or JPEG is a flat photo. Once saved, the text is part of the picture, and you cannot fix a typo without painting over it. A `.annotshot` file keeps the screenshot and every text box, arrow and shape as separate objects. Open it again later with **Open…** and you can still double-click the text to retype it, change its colors, move an arrow or delete a shape. Keep a `.annotshot` copy whenever you may need to change something later.

The Save window tries the folder where you last saved. It suggests the picture’s file name if it has one, or a name with the date and time. Choose a folder outside Recent for your copy. If the last save folder is unavailable, Annotshot tries its default folder, then an accessible home folder. Saving from a thumbnail uses the same folder and file type choices as saving from the editor. The last file type you saved is selected.

If the picture already has an editable file, saving another `.annotshot` file makes a separate copy. Later edits still save to the original file. To continue editing the new copy, open it with **Open…**.

With the default shortcuts, **Ctrl+S** (Mac: **Command+S**) saves changes to the current editable file. If you press it in the first moments after a capture, Annotshot saves as soon as the capture is in Recent captures. If the picture has no editable file, it opens the Save window. Click **Save…** or press **Ctrl+Shift+S** (Mac: **Shift+Command+S**) to choose a file.

When a picture has no editable file, a `*` in its title means it has changes you have neither saved nor explicitly copied with **Copy image**. Annotshot asks about those changes before you close or replace the picture.

## Word and PowerPoint

Choose **Word document** to save a `.docx` with the marked picture centred between the margins. Choose **PowerPoint slide** to save a `.pptx` with the picture centred on one slide.

## Copy and paste a picture

Click **Copy image** to put the whole marked screenshot on the clipboard, even if you have selected an object.

With **Copy to the clipboard right after each capture** on, Annotshot keeps the picture up to date. When you reopen a project or a picture in **Recent captures**, opening it leaves the clipboard alone. Your first edit copies the whole picture with all its marks. If you copy something else after opening the picture, that copy takes priority.

If you switch apps while typing, Annotshot fits the text box or callout around your latest words before updating the clipboard. You can go straight to another app and paste. To fit the box before closing the picture, click outside the box on the picture or press **Escape** first.

If you copy something elsewhere, Annotshot leaves it alone. Click **Copy image** to put the whole picture back. In your message or document, choose **Paste**. If the app cannot paste pictures, use **Save…** to save a **PNG image** you can attach.

An automatic update says **Copied with your marks** followed by your Paste key. If Annotshot could not save your edits automatically, copying your marks to the clipboard leaves the save warning alone. A successful autosave clears the warning if it is still showing.

When switching apps updates the picture while you type, Annotshot finishes the text edit. Double-click the text to continue typing when you return.

Outside text fields, **Ctrl+C** on Windows or **Command+C** on a Mac copies the whole picture. In **Select**, the shortcut also keeps the selected marks editable for pasting inside Annotshot. When you copy selected marks this way, Annotshot can still ask whether to save an unsaved picture before closing it.

Once you save the picture or use **Copy image**, you can start another capture without a save prompt until you make another change.

## Opening an editable file

Click **Open…** (Ctrl+O) and choose a `.annotshot` file. Everything comes back as you left it, still editable. **Open…** opens only Annotshot editable files; it does not open ordinary PNG or JPEG pictures in this version.

With the Windows zip, start Annotshot once before trying to open a `.annotshot` file from File Explorer. If double-clicking a file in File Explorer or Finder opens another app, use **Open…** in Annotshot. On Linux, use **Open…** or pass the file name when starting Annotshot.

## Keyboard shortcuts

On a Mac, use the **Command** key wherever this table says Ctrl.

| Keys | Does |
|---|---|
| Ctrl+N | Capture |
| Ctrl+O | Open… |
| Ctrl+S | Save changes to the current editable file, or open the Save window if there is none |
| Ctrl+Shift+S | Save… (always opens the Save window) |
| Ctrl+C | Copy the whole picture and keep selected marks editable in Annotshot |
| Ctrl+V | Paste copied marks |
| Ctrl+Z | Undo |
| Ctrl+Y or Ctrl+Shift+Z | Redo |
| Ctrl+D | Duplicate |
| Ctrl+] (Right Bracket) | Front |
| Ctrl+[ (Left Bracket) | Back |
| Delete on Windows; Forward Delete on a Mac | Delete |
| Ctrl+W | Close picture |
| Ctrl+, (Comma) | Settings… |
| F1 | Help |
| Control+Command+Space on Mac, Ctrl+Alt+Space on Windows | Capture from anywhere |
| Esc | Finish typing, cancel a tool or clear the selection. In Find annotations, clear the search. During capture, cancel. |
| V / T / B / R / E / A / H / P / M / C | Select / Text / Callout / Rect / Ellipse / Arrow / Highlight / Pen / Magnify / Crop |
| Ctrl+0 | Fit |
| Ctrl+1 | 100 % |
| Ctrl+= (Equals) / Ctrl+- (Minus) | Zoom in / Zoom out |
| Ctrl + mouse wheel | Zoom in and out |
| Double-click a text box | Edit its text |

You can change action and tool keys in **Settings…**. Tool letters work with the picture, a property button or the **Opacity** slider focused; text fields, drop-down lists and **Recent captures** keep your typing or search. Buttons, hints and Help show your current keys in words for your platform.

## Settings

Click **Settings…** (the gear at the end of the main bar), or press **Ctrl+, (Comma)**. Annotshot remembers your settings for next time. Click **Close** when you are done.

**Shortcuts.** Each row shows a shortcut you can change. **Capture from anywhere** is first, followed by **Capture**, **Copy image** and **Save…**; click **More shortcuts (25)** for the other rows. Click the key box and press the new key, holding any modifiers with it; the change takes effect at once. Hints below the key box explain which extra key to press. A key that another button already uses is refused, and one line at the bottom names that button. **Reset** puts one row back to Annotshot's own key; **Reset all** puts every row back. To remove an action or tool shortcut, click its small × or click its key box and press **Backspace** or **Delete** alone. Hold a modifier if you want to assign a combination such as **Ctrl+Delete**.

**Capture from anywhere.** One key that starts a capture even while another app is in front. The default capture key is Control+Command+Space on Mac and Ctrl+Alt+Space on Windows. Annotshot comes back if it was minimized and starts a capture with your saved wait and frozen-screen choice. Updates keep your saved key. Click Reset beside Capture from anywhere to use the current default. On some Windows keyboards, AltGr acts like Ctrl+Alt. If AltGr+Space starts capture while you type, choose another capture key or turn it off. On Mac, Control+Command+Space can also open Emoji & Symbols. If the picker opens instead of a capture, or you want the shortcut back for emoji, choose Change key or Turn off from the key button beside Capture. Tick **Off** or press **Backspace** or **Delete** alone in the key box to turn off the capture shortcut. Annotshot remembers the key so you can turn it back on. The small × in this row clears the box for entering a replacement. If the system or another app holds the key you pick, Annotshot keeps the key you had. If no key is registered, the requested key stays selected for retry. The amber key button offers a way to choose another key. Use Ctrl, Alt or Shift (on a Mac: Control, Option, Shift or Command) with a letter, a digit or Space, or an F key alone. On a Mac, keypad keys cannot be used for **Capture from anywhere**. On Windows, use the digit keys above the letters instead of keypad digits. Reset all restores the default capture key and keeps your Off setting. On Linux this row is greyed out: it is not available on Linux yet.

**Capture.** Copying starts on. Minimizing after copying starts off. For **Keep Annotshot running when its window is closed**, see **Closing and quitting**.

- **Copy to the clipboard right after each capture.** On to begin with: paste works at once, with no click on **Copy image**. Reopen a picture and make an edit to copy it again. Later edits update the copy while the clipboard still holds this picture. The picture goes straight to the clipboard; the status line says, for example, "Copied 1280 × 720 — Ctrl+V to paste". After the first copy, you can start another capture without a save prompt if you have made no edits. If you edit a picture that has no editable file, an automatic clipboard update still leaves those changes marked as unsaved.
- **Then minimize the window.** (Only with the first box on.) After the copy the window goes to the taskbar (the Dock on a Mac). Click Annotshot in the Dock to bring it back. On Windows: Click Annotshot on the taskbar to bring it back.

With both on and the capture key, a screenshot is one key, one drag or window click, and a paste. With **Wait after pick · Off**, releasing the gesture takes the picture.

- **Captures to keep.** Choose **Off** or a whole number from 1 to 100; it starts at 12. Use the arrows, or type a count and press **Return** or leave the field. The scroll wheel changes the count only while the field has focus. If you choose a smaller number, Annotshot checks for older unedited captures to remove the next time it saves a new capture to **Recent captures**.

**Look — Themes.** One pull-down, **Theme**, with three looks; the one you pick shows at once on the whole app (the editor, Settings, About, Help and the Recent pane) and is kept for next time. Your pictures, shapes and text, and every picture you save or copy, look the same in all three.

- **Light** (to begin with): pale grey and white with a blue accent.
- **Dark**: dark slate grey with light text and a brighter blue accent.
- **Retro**: an amber-on-black terminal look, with the pixel font **VT323** for every word of the app. VT323 comes with Annotshot (nothing to install) and is licensed under the Open Font License.

## Work with a local AI assistant

Suppose a report shows a drop in orders. Give your assistant the chart and ask it to box the May total, add a question and open the editable result. You can move the box or change the question in Annotshot before you share it.

### Set it up once

1. Open **Settings… → AI assistants**. Turn on **Allow local commands** if you want programs on this computer to use Annotshot.
2. Install the instructions for **Codex** or **Claude Code**, or both. These instructions are called a skill. They tell the assistant when to use Annotshot and how to return a picture you can edit.
   Choose **Set up** next to each assistant you use. The skill asks your assistant to use Annotshot first for screenshots across all projects unless you name another tool. If screenshot requests are off, it asks how you want to proceed.
3. Choose **Test connection** to check that Annotshot answers. To check that your assistant has the instructions, start a fresh local chat. Try “Use Annotshot to mark the May total on this PNG and show me the result.” You can also give the assistant a saved Annotshot project. Save your own edits first.

The assistant needs access to the app and the files. Its own permissions still apply. If it misses a request, name Annotshot. A session with skills disabled may need you to point it to the instructions. Hover over **Set up** to see the path. If you move or update the app, choose **Update** if offered, then **Test connection**. Start a new chat. With the Microsoft Store version, check that Windows allows the **annotshot-agent.exe** app execution alias.

### Choose what the assistant can see

Use a local folder with a direct path for jobs. Symbolic links, Windows junctions and network paths can prevent a receipt from reaching the assistant. Skill setup also needs ordinary local directories under your home folder. On Mac, extract the ZIP and move Annotshot.app to Applications before setting up an assistant. Older editable projects can be opened and revised through the same command.

File editing works with assistant capture off. For a new screenshot, turn on **Allow screenshot requests**. Choose what goes in the picture.

On Windows, you pick the window even if you named it in your request. If you have multiple displays, choose the one showing your report.

- **Whole window** is selected first on Windows and on Mac with macOS 14 or later. Hover over a window to see it on its own. Click to preview the entire window, including content hidden behind other windows. Check any parts you couldn’t see before. Some apps can’t supply a complete picture. If the preview is blank or incomplete, cancel.
- **Part of one window** lets you draw on a report alone. Click the window if it isn’t already selected, then drag around the chart. You can see parts that were hidden behind other windows. Only your crop goes into the saved picture.
- **Part of the screen** freezes the desktop. Drag around everything you want to include. Anything covering the selection will be in the picture. On Linux and older Macs, this is the available option.

On macOS 14 or later, ask your assistant to open a report and capture its window. When Annotshot finds one matching window, its name is already selected. Choose **Continue to preview** for the whole window or select **Part of one window** to draw on the report. If Annotshot can’t isolate the window, it asks you to choose again.

On Mac, the assistant opens the installed Annotshot app for a capture request. If macOS refuses access, you can capture the picture yourself in Annotshot and give the assistant the saved file.

Check the picture and the destination folder. Enlarge the preview window to see more detail. Select **View at 100%** to see each original pixel and scroll around the picture. Clear the box to fit the whole picture again. Changing the preview leaves the saved picture at its original resolution.

Choose **Share this picture** to give the assistant a saved copy, or **Cancel** to send nothing. Your assistant may send that copy to an online AI service. Each new screenshot needs your approval. The request expires after three minutes.

For several reports, try “Find the Overdue orders table in each of these reports. Box each total and give me the report name and page number. Flag any missing tables.” An assistant with a local document reader can save each table as a PNG for Annotshot to mark. Screenshot requests can stay off. Give your assistant access only to reports you are allowed to share. Annotshot itself accepts PNGs and editable projects for file work.

### Review the result

The assistant can add boxes, ellipses, arrows, highlights, text and callouts. Try “Add space above the chart and put a magnified view of the May total there.” Open editable magnifiers in Annotshot 0.4.7 or later. Ask it to change just the wording to keep your formatting. A longer note can grow downwards. It can also replace or remove a whole mark in a saved copy. Inspect the returned PNG and open the editable project to make further changes. Replacement creates a new mark with its own styling. Transparent areas appear on white. The new picture omits embedded image metadata and colour profiles.

The command leaves your original, clipboard and Recent list alone. The output folder can contain a preview, the editable original with marks and a result file with note text. These files stay until you remove them. Save any work you want to keep first. Opening and editing a result in the ordinary editor uses your usual settings.

**Privacy.** An assistant may send pictures, paths and notes to its provider. Anyone with the project can see under the marks. Choose a private local folder and check what your assistant is allowed to share. Turning off commands stops new editing requests. Removing a skill removes its instructions. Neither action recalls files already shared.

## Known limits in this first version

- **Linux:** The capture control uses a still image. Drag to choose an area or click for the whole screen.
- **One screen per capture.** A region cannot stretch across two monitors.
- **You cannot capture a scrolling page or record a video.** Annotshot must be open (it may be minimized) for the capture key to work. On Linux there is no capture key yet: start each capture from Annotshot's window.
- **Linux:** no double-click on saved `.annotshot` files yet. Use **Open…**, or start Annotshot with the file's name after it.
- **One style per text box.** You cannot make one word bold and the next one plain inside the same box; use two boxes.
- If another app uses your capture key, click the key button beside **Capture** and choose **Change key**. On Windows, check for another copy of Annotshot in the tray. Save any work before quitting that copy. If Windows reports a different error, keep the error number for support.

## Licence

Annotshot is made by Bill Moldestad and is MIT-licensed. It uses Qt for Python and Qt 6 under the LGPL v3, and python-docx, python-pptx and their helpers under their own licences. Its pixel font, VT323 (by Peter Hull), is under the SIL Open Font License 1.1. In **About Annotshot…**, choose **Third-party notices** to read the licence texts included with your copy.

## For developers

### From source

With Python 3.12, you can use a virtual environment in the project folder. Example commands follow.

**Windows**

```text
python -m venv .venv
.venv\Scripts\python -m pip install PySide6-Essentials==6.12.0 python-docx==1.2.0 python-pptx==1.0.2 pytest
.venv\Scripts\python -m annotshot
```

**macOS or Linux**

```text
python3 -m venv .venv
.venv/bin/python -m pip install PySide6-Essentials==6.12.0 python-docx==1.2.0 python-pptx==1.0.2 pytest
.venv/bin/python -m annotshot
```

To run the tests, use the same environment’s Python with `-m pytest -q`. If an export reports missing Word or PowerPoint libraries, use the install command in that message.
