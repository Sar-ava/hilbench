"""Transports to the DUT command port.

`SerialTransport` talks to the real Pico over USB serial. `SimTransport`
answers the same protocol from the statistical DUT model in `sim.py`, so the
station, CI and the analysis all run without hardware.
"""

from __future__ import annotations

from typing import Protocol


class Transport(Protocol):
    def query(self, command: str) -> str: ...

    def set_cal_source(self, source: str) -> None:
        """Connect ADC channel 2 to 'gnd' or 'ref' (fixture relay / jumper)."""

    def close(self) -> None: ...


class DutTimeout(RuntimeError):
    pass


class SerialTransport:
    def __init__(self, port: str, baud: int = 115200, timeout_s: float = 2.0, interactive: bool = True):
        import serial  # lazy so the simulator does not need pyserial

        self._ser = serial.Serial(port, baud, timeout=timeout_s)
        self._ser.reset_input_buffer()
        self.interactive = interactive

    def query(self, command: str) -> str:
        self._ser.write((command + "\n").encode("ascii"))
        line = self._ser.readline().decode("ascii", errors="replace").strip()
        if not line:
            raise DutTimeout(f"no reply to {command!r}")
        return line

    def set_cal_source(self, source: str) -> None:
        # The low-cost fixture uses a jumper on ADC2; a production fixture
        # would drive a relay here instead.
        if self.interactive:
            label = "GND" if source == "gnd" else "the 2.500 V reference"
            input(f"Move the CAL jumper so ADC2 sees {label}, then press Enter...")

    def close(self) -> None:
        self._ser.close()
