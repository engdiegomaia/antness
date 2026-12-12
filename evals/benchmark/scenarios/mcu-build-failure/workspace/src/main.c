#include <stdio.h>
#include "led.h"

int main(void) {
    printf("blinking GPIO %d\n", led_pin());
    return 0;
}
