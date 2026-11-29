"""Selected public DevAddr allocations, not authenticated network identities.

Sources: LoRa Alliance NetID Allocations R119 (July 2026),
https://lora-alliance.org/wp-content/uploads/2026/07/NetID-Allocations_R119.pdf
and Helium documentation https://docs.helium.com/iot/lorawan-on-helium/.
This deliberately small registry is not a comprehensive allocation database.
"""
_ALLOCATIONS = (
    (0x78000000, 0xFE000000, "00003C", "Helium Foundation"),
    (0x74000000, 0xFE000000, "00003A", "Minol ZENNER Connect"),
    (0x72000000, 0xFE000000, "000039", "Amazon"),
    (0x76000000, 0xFE000000, "00003B", "Semtech"),
    (0x60000000, 0xFE000000, "000030", "SoftBank"),
    (0x6E000000, 0xFE000000, "000037", "Tektelic"),
    (0xE0020000, 0xFFFE0000, "600001", "Digita"),
    (0xE0040000, 0xFFFE0000, "600002", "Netmore"),
)


def lookup_network(dev_addr: str) -> dict:
    unknown = {"network": None, "net_id": None}
    if not isinstance(dev_addr, str) or len(dev_addr) != 8:
        return unknown
    try:
        addr = int(dev_addr, 16)
    except ValueError:
        return unknown
    if not 0 <= addr <= 0xFFFFFFFF:
        return unknown
    for prefix, mask, net_id, operator in _ALLOCATIONS:
        if addr & mask == prefix:
            return {"network": operator, "net_id": net_id}
    return unknown
