"""Read an "image" of the Modbus datastore with pymodbus.

The controller exposes a Modbus TCP slave; the energy service connects to it as
a client and reads coils and holding registers in a few contiguous blocks. The
result is a plain `{address: value}` dict used by the rest of the system.

pymodbus renamed the unit argument between 3.x releases (`slave=` then
`device_id=`); `_call` tries both so the code runs on either.
"""

from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional

from .modbus_catalog import BY_ADDR, REGISTERS, contiguous_ranges, to_int16

log = logging.getLogger("cpu_m.modbus_image")

HR_RANGES = contiguous_ranges(r.addr for r in REGISTERS if r.kind == "hr")
COIL_RANGES = contiguous_ranges(r.addr for r in REGISTERS if r.kind == "coil")


def _is_error(rr: Any) -> bool:
    return rr is None or (hasattr(rr, "isError") and rr.isError())


class ModbusImageReader:
    def __init__(self, *, host: str, port: int = 502, unit_id: int = 1, client: Any = None):
        self.host = host
        self.port = port
        self.unit_id = unit_id
        self._client = client  # injectable for tests
        self.last_ok = False
        self.last_error: Optional[str] = None

    async def connect(self) -> bool:
        try:
            if self._client is None:
                from pymodbus.client import AsyncModbusTcpClient

                self._client = AsyncModbusTcpClient(self.host, port=self.port)
            ok = await self._client.connect()
            self.last_ok = bool(ok)
            self.last_error = None if ok else "connection refused"
            return self.last_ok
        except Exception as exc:  # network or import errors: report, do not crash the loop
            self.last_ok, self.last_error = False, str(exc)
            log.warning("modbus connect failed: %s", exc)
            return False

    async def close(self) -> None:
        if self._client is not None:
            try:
                self._client.close()
            finally:
                self._client = None

    async def _call(self, method: str, start: int, count: int) -> Any:
        fn = getattr(self._client, method)
        rr = None
        for kwarg in ("slave", "device_id"):
            try:
                rr = await fn(start, count=count, **{kwarg: self.unit_id})
            except TypeError:
                continue
            if not _is_error(rr):
                return rr
        log.warning("%s %s x%s failed: %s", method, start, count, rr)
        return None

    async def read_all(self) -> Dict[int, Any]:
        """Return {address: value}: coils as 0/1, holding registers decoded as int."""
        out: Dict[int, Any] = {}
        if self._client is None or not getattr(self._client, "connected", False):
            if not await self.connect():
                return out

        for start, count in HR_RANGES:
            rr = await self._call("read_holding_registers", start, count)
            for i, raw in enumerate(list(getattr(rr, "registers", None) or [])):
                addr = start + i
                reg = BY_ADDR.get(addr)
                out[addr] = to_int16(raw) if (reg and reg.signed) else int(raw)

        for start, count in COIL_RANGES:
            rr = await self._call("read_coils", start, count)
            bits: List[bool] = list(getattr(rr, "bits", None) or [])[:count]
            for i, bit in enumerate(bits):
                out[start + i] = 1 if bit else 0

        self.last_ok = bool(out)
        self.last_error = None if out else "empty image"
        return out
