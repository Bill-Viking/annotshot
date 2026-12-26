# Annotshot on Mac and Linux

Take a screenshot, ask a question right on the chart and paste the result into a message. You can also [try the sample chart with an assistant](#try-the-sample-chart) without giving it permission to request screenshots.

[Mac](#mac) · [Linux](#linux) · [Mark up a picture](#mark-up-a-picture) · [Privacy](PRIVACY.md) · [Windows guide](QUICK-GUIDE.md)

## Mac

1. Download the **macOS ZIP** from [Releases](https://github.com/Bill-Viking/annotshot/releases/latest). It runs on Apple silicon (M1 or newer). Double-click the ZIP in Downloads and drag **Annotshot.app** into **Applications**. If you’re updating, quit the old copy with **Command+Q** first and choose **Replace**.
2. Open Annotshot from **Applications**. This build has an ad hoc signature and has not been notarized by Apple. If macOS cannot verify the developer, check that you got the app from this project and trust it. If you do, follow [Apple’s instructions](https://support.apple.com/en-us/102445) for **System Settings → Privacy & Security → Open Anyway**. Stop if macOS reports damage or malware.
3. Click **Capture**. If prompted, allow Annotshot in [Screen & System Audio Recording](https://support.apple.com/guide/mac-help/control-access-screen-system-audio-recording-mchld6aa7d23/mac) under **System Settings → Privacy & Security**. Quit and reopen Annotshot if prompted.
4. Drag around the chart or click a highlighted window. Press **Esc** to cancel.

### Seeing only wallpaper after an update?

If capture still fails while the switch is on, give the installed copy permission again.

1. Quit Annotshot. In **Screen & System Audio Recording**, select Annotshot and click **−**. This removes the permission entry. Your app and pictures stay put.
2. Click **+**. Press **Command+Shift+G**, paste `/Applications/Annotshot.app` and press **Return**.
3. Click **Open**, turn on Annotshot and reopen it from **Applications**. Try **Capture** again.

## Linux

1. Download the **Linux ZIP** from [Releases](https://github.com/Bill-Viking/annotshot/releases/latest). Extract it into a fresh folder. Keep the **Annotshot** folder and its contents together.
2. Open a terminal inside that folder and run `./Annotshot`. If you see “Permission denied”, run `chmod +x ./Annotshot` once and try again.
3. In an **X11 (Xorg)** session, click **Capture** in Annotshot. Drag around the chart or click for the entire screen. Linux has no system-wide capture shortcut or single-window capture in this version.

**Blank capture on Wayland?** Use an X11 session if available. You can still open a saved **.annotshot** project or give your assistant a PNG created with your desktop’s screenshot tool.

**Missing library?** If the startup error names `libxcb-cursor.so.0`, the Debian and Ubuntu package is `libxcb-cursor0`. Linux testing so far covers automated checks on Ubuntu.

## Mark up a picture

Choose **Rect** and draw a box around May. Annotshot returns to **Select** with the box selected. You can move or resize it right away. Choose **Callout** and type your question. Click away or press **Esc**. The bubble fits your words. Drag the tip to the number. If you edit the question later, the tip stays there. **Text** boxes fit the same way.

![A red box around May’s orders with a callout asking why orders fell.](guide/orders-marked.png)

**Need more room?** Finish a mark beyond the edge. The **Expand canvas…** button glows. Click it to see the suggested margins. Check for marks left outside an earlier crop and choose **Expand canvas**. The glow clears once the marks fit. To add space before drawing, right-click the picture and choose **Expand canvas…**.

![The highlighted Expand canvas button beside This arrow.](guide/expand-canvas.png)

Choose **Magnify** and drag around the figure. Start at **3×** or choose **1×** through **10×** under **Magnification**. Drag the close-up into the margin. The other circle stays on the figure.

- **Paste** into your message with **Command+V** on Mac or **Ctrl+V** on Linux. The clipboard updates as you work by default. If you copied something else, click **Copy image** first.
- **Keep editing** with **Save… → Annotshot editable**. Use **Open a saved file…** to reopen it. Send a PNG if your reader uses an older version that cannot show magnifiers.
- **Find it later** in **Recent → Find annotations**. Type words from a **Text** or **Callout** note. Search covers your annotations on pictures in Recent. It skips text printed in the original image.

## Try the sample chart

Both assistant options start off. Use this example with a separate assistant installed on the same computer. Setup installs instructions that ask your assistant to use Annotshot first for screenshots across projects.

1. Save the [unmarked orders chart](guide/orders.png) as a PNG. In **Settings → AI assistants**, turn on **Allow local commands**. This lets other local programs ask Annotshot to read pictures and projects. Leave **Allow screenshot requests** off.
2. Choose **Set up** beside **Codex** or **Claude Code**.
3. Choose **Test connection** to check that Annotshot answers. Start a fresh chat with your assistant and send the PNG with this request.

> Use Annotshot to box the May total and add a note asking why orders fell. Save a PNG and an editable copy.

Open the returned **.annotshot** file and move the question. The PNG is ready to share. You can also ask the assistant to add a margin and magnify the number.

If you move or update the app, choose **Update** if offered under **Settings → AI assistants**, then **Test connection**. [More about assistant setup](USER-MANUAL.md#work-with-a-local-ai-assistant).

## Ask for a new screenshot

Turn on **Allow screenshot requests** separately. Try “Use Annotshot to take a screenshot of the orders report.” You choose what to share.

- **macOS 14 or later** — Your assistant can suggest a window by name. Check the title. **Whole window** starts selected. Choose **Part of one window** to drag around just the chart. Both modes exclude overlapping windows and can reveal content they covered.
- **All supported Macs and Linux on X11** — **Part of the screen** includes anything visible over the area you draw. This is the only assistant capture mode on older Macs and Linux. Move other windows out of the way first.

Check the picture and folder. **View at 100%** lets you inspect small details. Choose **Share this picture** to save that selection for the assistant. **Cancel** returns no picture. Each new screenshot needs your approval.

**Before sharing work**, remember that your assistant may send pictures and notes to its provider. Editable files contain the original picture beneath the marks. Assistant results stay in the request folder, separate from Recent and the clipboard. See [privacy and storage](PRIVACY.md) and the [full manual](USER-MANUAL.md).
