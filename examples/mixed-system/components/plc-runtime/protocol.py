"""Frame format shared with the I/O coprocessor: STX, command, value (2 bytes), checksum."""
STX = 0x02


def encode(command: int, value: int) -> bytes:
    body = bytes([STX, command & 0xFF, (value >> 8) & 0xFF, value & 0xFF])
    return body + bytes([sum(body) & 0xFF])


def decode(frame: bytes) -> tuple[int, int]:
    if len(frame) != 5 or frame[0] != STX or sum(frame[:4]) & 0xFF != frame[4]:
        raise ValueError(f"invalid frame {frame.hex()}")
    return frame[1], (frame[2] << 8) | frame[3]
