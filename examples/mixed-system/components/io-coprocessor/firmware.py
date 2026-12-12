"""Stand-in for the MCU firmware's command handler (the real one would be C on the coprocessor)."""
STX = 0x02
READ_LEVEL, SET_VALVE = 0x10, 0x20


class Coprocessor:
    def __init__(self, level: int = 500) -> None:
        self.level, self.valve_open = level, False

    def handle(self, frame: bytes) -> bytes:
        if len(frame) != 5 or frame[0] != STX or sum(frame[:4]) & 0xFF != frame[4]:
            return self._frame(0xEE, 0)
        command, value = frame[1], (frame[2] << 8) | frame[3]
        if command == SET_VALVE:
            self.valve_open = bool(value)
            return self._frame(SET_VALVE, value)
        if command == READ_LEVEL:
            return self._frame(READ_LEVEL, self.level)
        return self._frame(0xEE, command)

    @staticmethod
    def _frame(command: int, value: int) -> bytes:
        body = bytes([STX, command, (value >> 8) & 0xFF, value & 0xFF])
        return body + bytes([sum(body) & 0xFF])
