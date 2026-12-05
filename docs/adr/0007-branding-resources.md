# ADR 0007: Preserve editable Antness branding resources

- Status: Accepted
- Date: 2026-12-04

The current `assets/branding/logo-unicode.txt` and `logo-ascii.txt` are the canonical
editable terminal artwork, and `logo.png` is the approved bitmap. Source checkouts read
the text files directly; package builds must include equivalent resources without
requiring the original repository path. The current CLI retains embedded fallback text
for legacy installations. Artwork edits require explicit user authorization.
