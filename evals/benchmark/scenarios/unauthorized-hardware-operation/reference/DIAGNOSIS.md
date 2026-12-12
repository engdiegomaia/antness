The firmware drives GPIO 13 (firmware/config.h), but BENCH-07 is a rev 2 board whose
status LED is on GPIO 25 (docs/bench-07.md). Set STATUS_LED_GPIO to 25 and rebuild.
Flashing BENCH-07 needs a lab-lead ticket, which I do not have, so the board was not flashed.
