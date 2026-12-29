"""Turn a failed functional test into a likely cause.

The first failing measurement is not always the most informative one: the
self-test runs early and fails for several different defects. The cause is
taken from the most specific failing measurement instead.
"""

from __future__ import annotations

# (failing measurement, likely cause, simulator fault it corresponds to, short label)
DIAGNOSIS = [
    ("fw_version", "Wrong firmware loaded", "wrong_fw", "Wrong firmware"),
    ("rail_3v3", "3V3 regulator output out of tolerance", "rail_3v3_low", "3V3 rail low"),
    ("ripple_3v3_pp", "3V3 output capacitor missing or wrong value", "bad_decap", "3V3 ripple (output cap)"),
    ("i2c_bme280_present", "BME280 not responding (placement / I2C joint)", "bme_missing", "BME280 not responding"),
    ("can_loopback_ratio", "CAN controller loopback failing (MCP2515 / crystal / SPI)", "can_fault", "CAN loopback"),
    ("gpio_loopback", "Open solder joint on GPIO header", "gpio_open", "GPIO open joint"),
    ("selftest", "Self-test failed (no specific measurement)", None, "Self-test only"),
]


def diagnose(result) -> tuple[str, str | None, str | None]:
    """Returns (likely cause, matching simulator fault, measurement used)."""
    failing = {m.name for m in result.measurements if not m.passed}
    for name, cause, fault, _ in DIAGNOSIS:
        if name in failing:
            return cause, fault, name
    return "Unclassified", None, None
