# How it stays private

Annotshot captures and edits pictures on your computer. The app has no upload feature. You choose what to paste into another app or save as a file.

### When Annotshot captures

For ordinary editing, a capture starts when you use a capture button, tray command or keyboard shortcut. Keeping Annotshot running after you close its window lets you start another capture. Leaving it running does not start a capture by itself.

### When you use an AI assistant

Assistant commands and assistant screen capture start off. You can use the editor without either. In **Settings… → AI assistants** you can install instructions for a local assistant. The instructions describe the app and how to run it. Installing them gives the assistant no new system permissions.

When you turn on commands, local programs that can run Annotshot can ask it to read a named PNG or saved project and return a preview, the words in the annotations and an edited copy. The switch applies to all such callers. A program can also check the app version and whether commands and capture are enabled. With commands off, Annotshot still reads the request file and writes a small status or refusal receipt beside it.

Assistant screen capture has a separate switch. The window list stays on your computer. On macOS 14 or later, an assistant can suggest a window by app name and title. You can confirm it or make your own selection.

On Windows and macOS 14 or later, **Whole window** starts selected. It previews one window in memory, including parts hidden behind other windows. Hovering can reveal that content on your display. With **Part of one window**, you draw on the frozen window alone, including any previously hidden parts. Only the cropped area is saved, even in the editable file.

With **Part of the screen**, anything visible over that area is included. This is the only assistant capture mode on Linux and older Macs. On Linux, use X11 for screen capture. Review the picture and destination before sharing. Only the picture you approve goes to the request folder. Cancel or let the request expire to return no picture.

The assistant command does not add pictures to Recent or copy them to the clipboard. The request folder can hold file paths, note text, previews and editable originals. An interrupted write can leave partial results there. These files have no automatic expiry. Keep the folder private and outside shared or synced folders. Remove it when you have saved what you need.

**Your assistant has its own privacy rules.** It may send pictures and text to its provider or retain them in chat history. Check those rules before giving it access. Turning off commands or removing the instructions leaves existing files and conversations in place.

### Where pictures are kept

By default, Annotshot saves each completed capture as a PNG in Recent captures. The folder is `Pictures/Annotshot/Recent` inside your home folder. The Microsoft Store edition uses `Captures/Recent` in its app data folder.

When you edit a kept capture, Annotshot saves a separate `.annotshot` file beside the PNG. The editable file includes the original picture and your marks. Someone you give that file to can see the picture underneath your marks. Annotshot does not encrypt these files. If a save or removal is interrupted, hidden recovery files in Recent may also contain pictures or edits. Annotshot keeps them when it cannot safely finish recovery.

You choose where to save exports. When Annotshot saves a picture, an editable project, a Word document or a PowerPoint slide, it uses a temporary file beside the destination. On macOS, capturing a live window also uses a temporary PNG.

When a capture falls outside the number in **Captures to keep** (it starts at 12), Annotshot removes it from Recent at the next capture if it has no saved edits. Captures with saved edits can stay longer. Pictures from an earlier version stay until you delete them. If Annotshot cannot safely identify interrupted work, it pauses automatic removal and warns you when it keeps a new capture. More pictures can remain than the number you chose. Deleting visible captures can leave hidden recovery files in the folder. To stop keeping new captures, set **Captures to keep** to **Off** in **Settings… → Capture**. Pictures already there stay there.

To find a kept picture, right-click its thumbnail in the editor’s **Recent captures** pane and choose **Show in folder**. **Delete** removes that capture and its saved edits from Recent. **Clear recent captures** asks before removing them all. Copies you saved elsewhere stay where you put them.

![Recent captures on macOS with a sample thumbnail and the menu for finding or deleting it.](privacy/recent-menu-macos.png)

On macOS, Show in folder opens the folder containing the capture.

### What goes on the clipboard

By default, Annotshot also copies each capture to the clipboard so you can paste it. Opening a saved picture or a recent capture leaves the clipboard alone. The first edit copies the whole marked picture, replacing what was on the clipboard when you opened it. If you copy something else after opening, even before the first edit, Annotshot leaves that copy alone. Choose **Copy image** to resume automatic updates. Clipboard history or sync services on your device may retain earlier copies. To stop automatic copying, turn off **Copy to the clipboard right after each capture** in **Settings… → Capture**. You can still choose **Copy image** when you want to paste a marked picture.

The normal Copy shortcut puts the **whole screenshot**, including all its marks, on the system clipboard when you are working on the picture. If you selected marks with Select, Annotshot also keeps those marks editable in memory for pasting within the same session. While typing, Copy works on the selected words.

To share only the selected marks, right-click and choose **Copy objects**. With automatic copying on, pasting those marks into Annotshot or taking another capture puts the whole updated screenshot on the clipboard again. Check what is visible before pasting into another app.

![The Capture tab on Windows with automatic copying turned on and Captures to keep set to 12.](privacy/capture-settings-windows.png)

On Windows, the checkbox controls the clipboard copy and **Captures to keep** controls the saved copy. They work separately.

### When you open a web page

In the Windows Store edition, **Quit & Open Microsoft Store** asks Windows to open Annotshot’s product page. The request includes only the Store product ID. Your pictures, notes and file paths stay out of the request.

Annotshot has no automatic update check, usage reporting or remote crash reporting. When you choose **Send feedback…**, Annotshot shows a box with our address and two lines naming the Annotshot version and your system. Annotshot sends nothing. **Write an email** asks your system to open your mail program with the address, a subject and those two lines filled in; you read and send the message yourself. When you choose **Open on GitHub**, Annotshot asks your system to open a GitHub page. It does not attach your screenshot.
