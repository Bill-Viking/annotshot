# Annotshot · A short guide for Windows

Take a screenshot, mark it up and paste it into your message. Later, find the picture by searching the words you wrote on it.

Annotshot works offline without an account. By default it keeps a local copy and puts the picture on the clipboard. You can change both [privacy settings](#choose-what-to-keep) before your first capture.

[Mac and Linux](MAC-AND-LINUX.md) · [Full manual](USER-MANUAL.md) · [How privacy works](PRIVACY.md) · [Report a problem](https://github.com/Bill-Viking/annotshot/issues)

## Put the question right on the chart

Click **Capture** and drag over the chart. Choose **Rect** to box the number. Choose **Callout** to ask your question and point to the number.

**Running out of room?** Finish drawing your mark. If it crosses an edge, **Expand canvas…** lights up. Click it, check the suggested margins and choose **Expand canvas**. The glow clears when everything fits. You can also right-click the picture and choose **Expand canvas…** before you start a note.

Choose **Magnify** and drag around the number. Start at **3×** or choose **1×** through **10×** under **Magnification**. Drag the close-up into the margin. The other circle stays on the number.

Switch to your message and press **Ctrl+V**. With automatic copying on, the whole marked picture is ready. When you reopen a picture, your first edit makes it ready to paste again. If you copied something else, click **Copy image** to put the screenshot back on the clipboard.

![A box around May’s orders and a callout asking why orders fell.](guide/01-report.png)

## Ask your assistant to mark the chart

Try it first with the [sample chart](guide/orders.png). Save the PNG to your PC. You can leave screenshot requests off.

In **Settings → AI assistants**, turn on **Allow local commands**. This lets other programs on your PC ask Annotshot to work with pictures. Choose **Set up** beside your assistant. This installs instructions asking it to use Annotshot first for screenshots across projects. Choose **Test connection** to check that Annotshot answers. [See how setup works](USER-MANUAL.md#work-with-a-local-ai-assistant).

**Connection failed in the Store edition?** Search Windows Settings for **App execution aliases**. Check that **annotshot-agent.exe** is on, then try **Test connection** again.

Start a fresh chat with your assistant and send the PNG with this request.

“Use Annotshot to box the May total and add a note asking why orders fell. Save a PNG and an editable copy.”

Open the **.annotshot** copy to move the box or edit the question. Your assistant may send the picture and notes to its provider.

**Want a new screenshot instead?** Turn on **Allow screenshot requests** and ask your assistant to take a screenshot of the orders report. Pick the display showing your report if asked. On Windows you choose the window yourself.

- **Whole report** — Leave **Whole window** selected and click the report.
- **Just the chart** — Choose **Part of one window**, click the report and drag around the chart. Other windows stay out of the picture.
- **Everything visible in a rectangle** — Choose **Part of the screen** and drag. Your selection includes anything covering the chart.

Check the preview before you choose **Share this picture**. A window capture can reveal parts hidden behind other windows. Choose **Cancel** to share nothing. Each new screenshot needs your approval.

## Show the steps

Choose **Text**. Click to start typing or drag to set the starting width. Click away or press **Esc** when you're done. Both **Text** and **Callout** fit the box around your words. Drag a handle afterward if you want more space.

Add an arrow. Annotshot returns to **Select** with the arrow selected. Drag it to move it or choose **Head** to change the tip. Pick **None** to make a line or **Filled** to put the arrowhead back.

To reuse a mark, choose **Select**, click the mark, press **Ctrl+C** and then **Ctrl+V**. Move the copy and edit it. Pasting into another app gives you the whole picture. To share just the selected marks, right-click and choose **Copy objects**.

![Three numbered notes point to the email field, access choice and Invite button.](guide/02-guide.png)

## Make the change clear

Circle the old date, draw an arrow to the new one and add a note. Choose **Save…** and **Annotshot editable** to keep a copy you can revise. The next time the date changes, move the arrow and edit the note.

To share the finished picture, paste it or save a PNG. You can also save it on a Word page or a PowerPoint slide. Those copies contain the finished picture. Keep the editable file for later changes.

![A project schedule with Wednesday circled and an arrow proposing Friday after testing.](guide/03-schedule.png)

## Find it by what you wrote

Suppose you remember asking for net 30 terms on a quote. Open **Recent** and type **net 30** into **Find annotations**. Open the matching thumbnail. Press **Esc** in the search box to bring back the full list.

Search reads the words you added with **Text** or **Callout** on pictures kept in Recent. Words in the original screenshot and files saved only elsewhere are outside that search.

![Searching Recent for net 30 finds the quote marked Request net 30 terms.](guide/04-search.png)

## Choose what to keep

Annotshot captures when you ask. It works on your computer and has no screenshot upload, advertising, usage reporting or automatic crash reporting. Press **F1** in the editor to read the included manual offline. Choosing an online link opens your browser. Annotshot does not attach a picture. **Write an email** opens a draft in your mail app for you to review and send.

![Capture settings with automatic copying checked and Captures to keep set to 12.](guide/05-privacy.png)

In **Settings → Capture**, two controls work independently.

- **Captures to keep** starts at 12. Edited pictures can stay longer. Choose **Off** to stop keeping new captures in Recent. Earlier files stay in place. Interrupted saves can leave recovery copies. Annotshot adds no encryption of its own.
- **Copy to the clipboard right after each capture** starts checked. Clear it to copy only when you choose. Windows clipboard history or sync may retain or share earlier copies. A folder you save into may also sync.

**Before sharing sensitive work**, check the entire picture. An editable file contains the original screenshot. Someone can move a box and read what is underneath. Leave sensitive material out of the capture or use an approved redaction tool and inspect the final export.

See [How it stays private](PRIVACY.md) for file locations, removal and recovery. For every command and shortcut, see the [user manual](USER-MANUAL.md).

## Update the Store edition

Save your work and close the editor. If Annotshot is still running, look for its icon near the clock, including the hidden icons.

- **Coming from 0.4.6 or earlier** — Right-click the icon and choose **Quit Annotshot**. Open Microsoft Store and find Annotshot.
- **From 0.4.7 onward** — Right-click the icon and choose **Quit & Open Microsoft Store**.

Select **Update** if offered. If the Store says Annotshot is in use, quit it from the tray and choose **Retry**.
