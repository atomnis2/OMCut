# Media assets

`omcut-window.png` is a UI preview rendered from `omcut-window.svg`. It mirrors the v0.1 Tk layout, but it is **not a live screen capture**. Replace it with a real screenshot before a public launch if you want the README to show the shipping window.

## Capture a real screenshot (macOS)

1. Grant **Screen Recording** permission to Terminal in **System Settings → Privacy & Security → Screen Recording**.
2. Launch the app:

   ```bash
   omcut gui
   ```

3. Capture the window:

   ```bash
   screencapture -w docs/assets/omcut-window.png
   ```

   Then click the OMCut window. `screencapture -w` captures the selected window with its shadow.

## Record a short demo GIF (optional)

1. Record a window with QuickTime or `Cmd+Shift+5`.
2. Convert it to a compact GIF:

   ```bash
   ffmpeg -i demo.mov -vf "fps=12,scale=940:-1:flags=lanczos" \
     -loop 0 docs/assets/omcut-demo.gif
   ```

Keep the GIF under ~10 MB so GitHub renders it quickly. A 15–30 second loop of “run recipe → review plan → apply to duplicate” is enough.
