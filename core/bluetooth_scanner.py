import asyncio
from bleak import BleakScanner


async def _discover_async(timeout: float = 5.0, radiacode_only: bool = True):
    devices = await BleakScanner.discover(timeout=timeout)
    results = []
    for d in devices:
        name = (d.name or "").strip()
        if radiacode_only and "radiacode" not in name.lower():
            continue
        results.append((name or "Unknown BLE Device", d.address))
    return results


def scan_radiacode_devices(timeout: float = 5.0, radiacode_only: bool = True):
    """Scans for nearby BLE devices and returns a list of (name, mac_address) tuples."""
    return asyncio.run(_discover_async(timeout=timeout, radiacode_only=radiacode_only))


if __name__ == "__main__":
    print("Scanning for nearby Bluetooth devices...")
    found = scan_radiacode_devices(timeout=5.0, radiacode_only=False)
    for name, addr in found:
        print(f"Name: {name} | MAC: {addr}")
    print("Scan complete.")