# MyWhoosh steering

Add MyWhoosh steering to V-Steer 0.2.3. A ready Zwift Controls connection takes priority.
Otherwise V-Steer uses the foreground MyWhoosh window. The tray reports the selected game or
shows neutral waiting text.

- [ ] Route each VS200 tap through the existing direction mapping. Send MyWhoosh one extended
  arrow-key press and release for each tap. Check focus and Zwift priority just before key-down.
- [ ] Reflect Zwift readiness and the recognized MyWhoosh window in the tray text and icon,
  including while the MyWhoosh window is in the background. Keep the remote available while
  steering is in use, and release a held key when V-Steer stops.
- [ ] Test routing on Zwift connect and disconnect, focus changes, queued taps, and shutdown.
  Run the full suite and the PyInstaller smoke check, then verify both games with the VS200.
