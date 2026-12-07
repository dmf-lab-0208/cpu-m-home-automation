import asyncio

from cpu_m.config import facades, load_config, site
from cpu_m.modbus_catalog import (
    BY_ADDR, REGISTERS, by_domain, contiguous_ranges, decode, to_int16, validate_catalog,
)
from cpu_m.modbus_image import COIL_RANGES, HR_RANGES, ModbusImageReader


def test_catalog_has_no_duplicates():
    assert validate_catalog() == []
    assert len(BY_ADDR) == len(REGISTERS)


def test_domains_present():
    assert {r.domain for r in REGISTERS} >= {"energy", "irrigation", "weather"}
    assert by_domain("weather")


def test_to_int16():
    assert to_int16(0) == 0
    assert to_int16(32767) == 32767
    assert to_int16(32768) == -32768
    assert to_int16(65535) == -1


def test_decode_signed_grid_power_and_scaled_temperature():
    assert decode(BY_ADDR[2316], 65436) == -100  # 100 W exported
    assert decode(BY_ADDR[2300], 215) == 21.5


def test_contiguous_ranges():
    assert contiguous_ranges([]) == []
    assert contiguous_ranges([1, 2, 3, 7, 8]) == [(1, 3), (7, 2)]
    assert contiguous_ranges([1, 3], max_gap=2) == [(1, 3)]


def test_ranges_cover_every_register():
    hr = {a for s, c in HR_RANGES for a in range(s, s + c)}
    coils = {a for s, c in COIL_RANGES for a in range(s, s + c)}
    assert {r.addr for r in REGISTERS if r.kind == "hr"} <= hr
    assert {r.addr for r in REGISTERS if r.kind == "coil"} <= coils


class _Resp:
    def __init__(self, registers=None, bits=None):
        self.registers, self.bits = registers or [], bits or []

    def isError(self):
        return False


class FakeClient:
    """Mimics pymodbus 3.x where the unit argument is `device_id`."""

    connected = True

    def __init__(self):
        self.calls = 0

    async def connect(self):
        return True

    def close(self):
        pass

    async def read_holding_registers(self, start, count=1, device_id=None):
        self.calls += 1
        regs = [0] * count
        for i in range(count):
            if start + i == 2316:
                regs[i] = 65436
            if start + i == 2318:
                regs[i] = 80
        return _Resp(registers=regs)

    async def read_coils(self, start, count=1, device_id=None):
        return _Resp(bits=[start + i == 3000 for i in range(count)])


def test_reader_decodes_image_and_falls_back_to_device_id():
    reader = ModbusImageReader(host="unused", client=FakeClient())
    image = asyncio.run(reader.read_all())
    assert image[2316] == -100
    assert image[2318] == 80
    assert image[3000] == 1 and image[2000] == 0
    assert reader.last_ok


def test_config_example_loads():
    cfg = load_config("config.example.yaml")
    s = site(cfg)
    assert -90 <= s["lat"] <= 90 and -180 <= s["lon"] <= 180
    assert facades(cfg)["south"] == 180
