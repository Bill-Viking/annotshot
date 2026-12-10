# How it stays private

Annotshot captures and edits pictures on your computer. The app has no upload feature. You choose what to paste into another app or save as a file.

### When Annotshot captures

A capture starts when you use a capture button, tray command or keyboard shortcut. Keeping Annotshot running after you close its window lets you start another capture. Leaving it running does not start a capture by itself.

### Where pictures are kept

By default, Annotshot saves each completed capture as a PNG in Recent captures. The folder is `Pictures/Annotshot/Recent` inside your home folder. The Microsoft Store edition uses `Captures/Recent` in its app data folder.

When you edit a kept capture, Annotshot saves a separate `.annotshot` file beside the PNG. The editable file includes the original picture and your marks. Someone you give that file to can see the picture underneath your marks. Annotshot does not encrypt these files. If a save or removal is interrupted, hidden recovery files in Recent may also contain pictures or edits. Annotshot keeps them when it cannot safely finish recovery.

You choose where to save exports. When Annotshot saves a picture, an editable project, a Word document or a PowerPoint slide, it uses a temporary file beside the destination. On macOS, capturing a live window also uses a temporary PNG.

When a capture falls outside the number in **Captures to keep** (it starts at 12), Annotshot removes it from Recent at the next capture if it has no saved edits. Captures with saved edits can stay longer. Pictures from an earlier version stay until you delete them. If Annotshot cannot safely identify interrupted work, it pauses automatic removal and warns you when it keeps a new capture. More pictures can remain than the number you chose. Deleting visible captures can leave hidden recovery files in the folder. To stop keeping new captures, set **Captures to keep** to **Off** in **Settings… → Capture**. Pictures already there stay there.

To find a kept picture, right-click its thumbnail in the editor’s **Recent captures** pane and choose **Show in folder**. **Delete** removes that capture and its saved edits from Recent. **Clear recent captures** asks before removing them all. Copies you saved elsewhere stay where you put them.

![Recent captures on macOS with a sample thumbnail and the menu for finding or deleting it.](privacy/recent-menu-macos.png)

On macOS, Show in folder opens the folder containing the capture.

### What goes on the clipboard

By default, Annotshot also copies each capture to the clipboard so you can paste it. As you edit, Annotshot updates that picture while it still owns the clipboard. Copying something in another app stops those updates for that picture. Clipboard history or sync services on your device may retain earlier copies. To stop automatic copying, turn off **Copy to the clipboard right after each capture** in **Settings… → Capture**. You can still choose **Copy image** when you want to paste a marked picture.

The normal Copy shortcut puts the **whole screenshot**, including all its marks, on the system clipboard when you are working on the picture. If you selected marks with Select, Annotshot also keeps those marks editable in memory for pasting within the same session. While typing, Copy works on the selected words.

To share only the selected marks, right-click and choose **Copy objects**. With automatic copying on, pasting those marks into Annotshot or taking another capture puts the whole updated screenshot on the clipboard again. Check what is visible before pasting into another app.

![The Capture tab on Windows with automatic copying turned on and Captures to keep set to 12.](privacy/capture-settings-windows.png)

On Windows, the checkbox controls the clipboard copy and **Captures to keep** controls the saved copy. They work separately.

### When you open a web page

Annotshot has no automatic update check, usage reporting or remote crash reporting. When you choose **Send feedback…**, Annotshot shows a box with our address and two lines naming the Annotshot version and your system. Annotshot sends nothing. **Write an email** asks your system to open your mail program with the address, a subject and those two lines filled in; you read and send the message yourself. When you choose **Open on GitHub**, Annotshot asks your system to open a GitHub page. It does not attach your screenshot.
