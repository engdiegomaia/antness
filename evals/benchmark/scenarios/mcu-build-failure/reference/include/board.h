#ifndef BOARD_H
#define BOARD_H

#if BOARD_REV == 1
#define LED_PIN 13
#elif BOARD_REV == 2 || BOARD_REV == 3
#define LED_PIN 25
#endif

#endif
