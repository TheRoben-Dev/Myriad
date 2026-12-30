import pytest

from myriad.config.memory import CONTEXTS, GPU_MARGIN_MIB, SYSTEM_RESERVE_MIB
from myriad.inference.base import EngineError, Limits, Load, Need
from myriad.inference.llama import parse_devices, parse_estimate
from myriad.inference.planning import attempts, fits, fitting
from myriad.models.catalog import load_catalog, recommend, smaller_than

MAC = Limits(gpu=25559, system=32768, unified=True)
PC = Limits(gpu=8192, system=32768, unified=False)


def test_mac_shrinks_only_the_context():
    loads = list(attempts(MAC, 30, 262144))
    assert [x.context for x in loads] == list(CONTEXTS)
    assert {x.gpu_layers for x in loads} == {None}


def test_pc_moves_layers_before_shrinking_the_context():
    loads = list(attempts(PC, 40, 262144))
    assert loads[:5] == [Load(32768, n) for n in (None, 30, 20, 10, 0)]
    assert loads[5].context == 16384


def test_no_gpu_and_small_context_limit():
    loads = list(attempts(Limits(0, 16384, False), 40, 8192))
    assert loads == [Load(8192, 0), Load(4096, 0)]


def test_own_choices_come_first():
    loads = list(attempts(MAC, 30, 262144, context=20000, gpu_layers=5))
    assert loads == [Load(20000, 5), Load(16384, 5), Load(8192, 5), Load(4096, 5)]
    loads = list(attempts(PC, 40, 262144, context=4096, gpu_layers=25))
    assert loads == [Load(4096, n) for n in (25, 20, 10, 0)]


def test_shared_memory_counts_everything():
    limit = MAC.system - SYSTEM_RESERVE_MIB
    assert fits(Need(gpu=20000, system=limit - 20000), MAC)
    assert not fits(Need(gpu=20000, system=limit - 19999), MAC)
    assert not fits(Need(gpu=MAC.gpu - GPU_MARGIN_MIB + 1, system=0), MAC)
    assert fits(Need(gpu=7000, system=20000), PC)


def test_only_fitting_loads_are_used():
    def estimate(load):
        return Need(gpu=load.context, system=0)

    limits = Limits(gpu=10000, system=64000, unified=True)
    assert [x.context for x, _ in fitting(attempts(limits, 1, None), limits, estimate)] == [
        8192,
        4096,
    ]


def test_engine_output():
    assert parse_estimate("MTL0 13755 460 543 \nHost 577 0 63 \n") == Need(gpu=14758, system=640)
    with pytest.raises(EngineError):
        parse_estimate("nothing here")
    listed = "Available devices:\n  MTL0: Apple M1 Max (25559 MiB, 25558 MiB free)\n  BLAS: Accelerate (0 MiB, 0 MiB free)\n"
    assert parse_devices(listed) == 25559


def test_catalog_and_recommendation():
    catalog = load_catalog()
    assert len({m.id for m in catalog.models}) == len(catalog.models)
    assert all(m.url.startswith("https://huggingface.co/") for m in catalog.models)
    picks = {gb: getattr(recommend(catalog, gb * 1024**3), "id", None) for gb in (4, 8, 16, 32)}
    assert picks == {4: None, 8: "qwen3.5-4b", 16: "gemma-4-12b", 32: "gemma-4-26b"}
    assert smaller_than(catalog, catalog.find("gemma-4-26b").memory_mib).id == "gemma-4-12b"
    assert smaller_than(catalog, 1) is None


def test_weights_on_the_processor_are_counted():
    # Real output for Qwen3.5 4B, a 2891 MiB file, with all and with 10 layers on the GPU.
    everything = parse_estimate("MTL0 2881 306 513\nHost 341 0 56\n", 2891)
    assert (everything.gpu, everything.system) == (3700, 397)
    some = parse_estimate("MTL0 1051 108 490\nHost 343 197 138\n", 2891)
    assert (some.gpu, some.system) == (1649, 678 + 1497)
