import json
import sys

import pytest

from myriad.hardware import detect, parse_linux_gpu, parse_mac_gpu


def test_mac_gpu():
    profile = {"SPDisplaysDataType": [{"sppci_model": "Apple M1 Max", "sppci_cores": "24"}]}
    gpu = parse_mac_gpu(json.dumps(profile), "arm64")
    assert (gpu.name, gpu.cores, gpu.backend, gpu.unified_memory) == (
        "Apple M1 Max",
        24,
        "Metal",
        True,
    )


@pytest.mark.parametrize(
    "profile", [None, "", "not json", "{}", '{"SPDisplaysDataType": [{}]}', "[]"]
)
def test_unreadable_gpu_is_unknown(profile):
    assert parse_mac_gpu(profile, "arm64") is None


LAPTOP = """\
00:02.0 "VGA compatible controller" "Intel Corporation" "Raptor Lake-P [Iris Xe Graphics]" -r04 "Dell" "Device 0b1a"
01:00.0 "3D controller" "NVIDIA Corporation" "AD107M [GeForce RTX 4060 Max-Q / Mobile]" -ra1 "Dell" "Device 0b1a"
02:00.0 "Network controller" "Intel Corporation" "Wi-Fi 6E"
"""


def test_linux_gpu():
    gpu = parse_linux_gpu(LAPTOP, [], True)
    assert (gpu.name, gpu.backend) == ("NVIDIA GeForce RTX 4060 Max-Q / Mobile", "Vulkan")
    assert parse_linux_gpu(LAPTOP, [], False).backend is None
    # Without lspci the kernel still knows the maker.
    assert parse_linux_gpu(None, ["0x1234", "0x1002"], True).name == "AMD"
    assert parse_linux_gpu("", [], True) is None


def test_detect_this_machine(tmp_path):
    found = detect(tmp_path)
    assert 0 < found.memory_available <= found.memory_total
    assert 0 < found.disk_free <= found.disk_total
    if sys.platform == "darwin":
        assert found.os == "macOS" and found.cpu
    elif sys.platform == "linux":
        assert found.os != "Linux" and found.cpu_cores
