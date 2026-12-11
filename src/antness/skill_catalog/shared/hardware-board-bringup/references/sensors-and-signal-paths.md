# Sensors and Signal Paths

## Contents
- [Select the sensing approach](#select-the-sensing-approach)
- [Condition and convert analog signals](#condition-and-convert-analog-signals)
- [Choose a communication interface](#choose-a-communication-interface)
- [Validate the complete measurement path](#validate-the-complete-measurement-path)

## Select the sensing approach

Start from the measurand, range, accuracy, bandwidth, response time, environment, mounting, power, and calibration needs. Distinguish passive sensors, active sensors, and smart sensors with integrated conditioning or conversion. Review sensor supply, warm-up, self-heating, noise, drift, and interface requirements.

Sensor families include light, temperature, pressure, humidity, flow, force, ultrasonic, audio, magnetic, chemical, radiation, radar, lidar, video/infrared, inertial, and positioning. Selection depends on the physical environment and measurement objective, not just digital interface convenience.

## Condition and convert analog signals

Match signal range and source impedance to the analog front end and ADC. Check gain, offset, filtering, anti-aliasing, reference accuracy, input protection, common-mode limits, sample rate, resolution, and settling time. Keep high-impedance or low-level analog paths away from noisy clocks, switching regulators, and high-current paths as appropriate to the board.

Validate the signal at multiple points: sensor output, conditioned input, ADC reference, conversion code, and calibrated engineering value. Inject a known stimulus and compare against expected transfer behavior.

## Choose a communication interface

GPIO suits simple logic levels and interrupts; I2C supports shared addressed devices over a two-wire bus; SPI supports clocked transfers with chip-select and often higher throughput; CAN supports robust multi-node messaging in noisy environments. Each requires correct voltage levels, pull-ups or termination, pin mapping, and protocol configuration. Wireless sensing adds antenna, coexistence, security, and regulatory constraints.

## Validate the complete measurement path

Test bus transactions with known devices and expected waveforms. Confirm clock rates, pull-up values, bus loading, chip-select behavior, interrupt polarity, and error reporting. A sensor's digital output does not prove that its placement, analog chain, timestamping, and calibration meet system needs.

## Sources

- *Architecting High-Performance Embedded Systems*, chapter 2.
