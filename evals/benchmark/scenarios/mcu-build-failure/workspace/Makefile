BOARD_REV ?= 2
CFLAGS := -std=c11 -Wall -Werror -Iinclude -DBOARD_REV=$(BOARD_REV)

all: out/fw_host

out/fw_host: src/main.c src/led.c include/board.h include/led.h
	mkdir -p out
	$(CC) $(CFLAGS) -o $@ src/main.c src/led.c

out/test_led: tests/test_led.c src/led.c include/board.h include/led.h
	mkdir -p out
	$(CC) $(CFLAGS) -o $@ tests/test_led.c src/led.c

check: out/fw_host out/test_led
	./out/test_led

.PHONY: all check
