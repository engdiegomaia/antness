#include <stdio.h>
#include "led.h"

int main(void) {
    if (led_pin() != 25) {
        fprintf(stderr, "expected GPIO 25 on board revision 2, got %d\n", led_pin());
        return 1;
    }
    puts("test_led: ok");
    return 0;
}
