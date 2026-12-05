# ADR 0002: SDK and legacy Python compatibility

- Status: Accepted
- Date: 2026-12-04

The SDK core will target Python 3.12 or newer. Existing standalone tools retain their
documented Python 3.9 compatibility until migrated with feature parity. The repository
must state which compatibility applies to each entry point; package metadata must not
claim a broader range than the packaged core can support.
