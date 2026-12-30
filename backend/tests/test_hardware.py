import json
import sys

import pytest

from myriad.hardware import detect, parse_mac_gpu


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


def test_detect_this_machine(tmp_path):
    found = detect(tmp_path)
    assert 0 < found.memory_available <= found.memory_total
    assert 0 < found.disk_free <= found.disk_total
    if sys.platform == "darwin":
        assert found.os == "macOS" and found.cpu
