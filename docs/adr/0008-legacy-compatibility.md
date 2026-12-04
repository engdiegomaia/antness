# ADR 0008: Progressive legacy compatibility

- Status: Accepted
- Date: 2026-12-04

`python3 antness.py` and current MCU tool entry points remain supported through the
migration. New package entry points must delegate to shared implementations rather than
introduce divergent command logic. Removal requires behavior parity, documented
migration, and regression evidence.
