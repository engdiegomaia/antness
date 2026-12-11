# ACME K1 Reference Manual (synthetic), revision A

This document is synthetic and describes no real device.

## 12 Watchdog timer (WDOG)

### 12.4 Register map

The watchdog control register WDOG_CTRL is at offset 0x00 from the WDOG base address.
Bit 0 (EN) enables the watchdog. Once set, EN cannot be cleared until the next reset.

### 12.5 Timeout

The watchdog timeout period is (RELOAD + 1) x 1024 cycles of the 32.768 kHz LSI clock.
The reset value of RELOAD is 0x0FFF, giving a default timeout of 128 seconds.

## 13 Direct memory access (DMA)

The DMA controller supports burst lengths of 1, 4, 8 or 16 beats.
