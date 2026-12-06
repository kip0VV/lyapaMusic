# Changelog

## 0.1.2 — 2026-12-06

- Handle header dragging natively before WebKit receives mouse events.
- Fetch similar tracks from the Yandex catalogue instead of filtering imported likes.
- Fetch the artist catalogue when the same-artist filter is enabled.
- Save sign-in in macOS Keychain and restore it automatically; retain it during network failures.
- Rewrite the README around the product and first use.

## 0.1.1 — 2026-12-06

- Prepare compact window size and content before presenting it on the global shortcut.
- Resizable windows with separate saved sizes; only track results scroll in the main view.
- Native AVPlayer playback and queue, independent of the web interface.
- Release the web interface while hidden and restore its in-memory state when reopened.
- Resolve Yandex streams with codec-specific MIME types and a raw-stream fallback.
- Green icon with diagonal torn lettering.
- Keep user collections, credentials and runtime snapshots outside the distribution.

## 0.1.0 — 2026-12-06

Initial macOS preview release.

- Native Swift/AppKit shell with two window sizes and a global shortcut.
- First-launch shortcut guide, capture, cancellation and conflict feedback.
- Yandex Music sign-in, search, likes import and single-track like updates.
- Shared queue and local audio playback.
- SoundCloud single-track link downloads without account setup.
- Custom lyapa icon and self-contained Apple Silicon DMG.
- Local-only preferences and runtime authentication; no bundled user data.
