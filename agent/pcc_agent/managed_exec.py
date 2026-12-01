"""Apply a Torch allocator budget before approved ComfyUI startup. FubukiHanasaki."""

import os
import runpy
import sys


def gpu_budget(vram_mb, allocator_mb=None):
    if os.environ.get("CUDA_VISIBLE_DEVICES", "") in {"", "-1"}:
        return
    import torch

    if not torch.cuda.is_available() or torch.cuda.device_count() != 1:
        raise RuntimeError("Exactly one approved CUDA device is required")
    total = torch.cuda.get_device_properties(0).total_memory
    # Leave room for the CUDA context and allocations outside the Torch pool.
    usable = (
        int(allocator_mb) if allocator_mb is not None else int(vram_mb) - 256
    ) * 2**20
    if not 0 < usable <= min(total, int(vram_mb) * 2**20):
        raise RuntimeError("Invalid GPU allocator budget")
    torch.cuda.set_per_process_memory_fraction(usable / total, device=0)


def working_set_limit(memory_mb):
    if os.name != "nt":
        raise RuntimeError("Physical working-set hard limit requires Windows")
    import ctypes as C
    from ctypes import wintypes as W

    if not 1024 <= int(memory_mb) <= 12288:
        raise RuntimeError("Invalid video working-set hard limit")
    kernel = C.WinDLL("kernel32", use_last_error=True)
    kernel.GetCurrentProcess.restype = W.HANDLE
    kernel.SetProcessWorkingSetSizeEx.argtypes = [
        W.HANDLE,
        C.c_size_t,
        C.c_size_t,
        W.DWORD,
    ]
    kernel.SetProcessWorkingSetSizeEx.restype = W.BOOL
    if not kernel.SetProcessWorkingSetSizeEx(
        kernel.GetCurrentProcess(), 2**20, int(memory_mb) * 2**20, 0x4
    ):
        raise C.WinError(C.get_last_error())


if __name__ == "__main__":
    if os.environ.get("PCC_WORKING_SET_MB"):
        working_set_limit(int(os.environ["PCC_WORKING_SET_MB"]))
    gpu_budget(int(sys.argv[1]), os.environ.get("PCC_TORCH_ALLOCATOR_MB"))
    script = sys.argv[2]
    sys.argv = sys.argv[2:]
    sys.path.insert(0, os.path.dirname(script))
    runpy.run_path(script, run_name="__main__")
