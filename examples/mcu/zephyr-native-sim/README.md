# Zephyr native simulation

This example runs the Zephyr `native_sim` board as a host process. It has no board
pin assignments and does not access physical hardware.

Use Zephyr v4.5.0, west 1.4.0, CMake 3.20 or newer, Ninja, and the host C toolchain
required by Zephyr's native simulator.

```bash
python3 -m pip install west==1.4.0
west init -m https://github.com/zephyrproject-rtos/zephyr --mr v4.5.0 ~/zephyrproject
cd ~/zephyrproject
west update
west build -b native_sim /path/to/antness/examples/mcu/zephyr-native-sim/app
./build/zephyr/zephyr.exe
```

Expected output includes `Antness Zephyr native_sim reference`. For the official
native_sim workflow, see the [Zephyr v4.5.0 documentation](https://docs.zephyrproject.org/4.5.0/boards/native/native_sim/doc/index.html).
