"""SoAI - NVIDIA GPU discovery and classification utilities [backend/hardware/vendors/nvidia/discovery.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum, IntEnum, StrEnum
from typing import TYPE_CHECKING

from core.errors.exception_logging import log_handled_exception
from core.errors.recoverable_exceptions import RECOVERABLE_EXCEPTIONS
from core.imports.availability import module_available
from core.logging.trace import get_logger
from core.runtime.platform import get_runtime_platform
from core.system.commands import run_argv_capture
from core.validation.strict_integer import is_strict_int
from hardware.gpu_inventory.executable_resolution import acquire_gpu_executable
from hardware.vendors.nvidia.command_physical_binding import nvidia_smi_device_locator

if TYPE_CHECKING:
    from core.concurrency.deadlines import MonotonicDeadline
    from core.runtime.protocols import RuntimePlatformViewProtocol
    from core.types.json import JSONDict
    from hardware.vendors.nvidia.nvml import NvmlDeviceHandle

__all__ = (
    "NVIDIA_PRODUCT_BRAND_PROBE_STATE",
    "NvmlBrandType",
    "NvidiaControlMethod",
    "NvidiaGpuClass",
    "NvidiaGpuClassification",
    "NvidiaSmiBrandProbeState",
    "classify_nvidia_gpu",
    "query_nvidia_smi_ecc_support",
    "query_nvidia_smi_product_brand",
    "read_nvml_brand",
    "read_nvml_ecc_support",
    "refresh_nvidia_smi_product_brand",
    "resolve_nvidia_control_method",
)

LOGGER_NAME = "SoAI.hardware.vendors.discovery"
OPERATION = "hardware.nvidia.discovery.check_ecc_support"
OPERATION_READ_NVML_BRAND = "hardware.nvidia.discovery.read_brand"
NVIDIA_PRODUCT_BRAND_PROBE_STATE = "nvidia_product_brand_probe_state"


pynvml_module_ref = None
if module_available("pynvml"):
    import pynvml

    pynvml_module_ref = pynvml


class NvidiaGpuClass(Enum):
    PROFESSIONAL = "professional"
    CONSUMER = "consumer"
    UNKNOWN = "unknown"


class NvmlBrandType(IntEnum):
    UNKNOWN = 0
    QUADRO = 1
    TESLA = 2
    NVS = 3
    GRID = 4
    GEFORCE = 5
    TITAN = 6
    NVIDIA_VAPPS = 7
    NVIDIA_VPC = 8
    NVIDIA_VCS = 9
    NVIDIA_VWS = 10
    NVIDIA_CLOUD_GAMING = 11
    QUADRO_RTX = 12
    NVIDIA_RTX = 13
    NVIDIA = 14
    GEFORCE_RTX = 15
    TITAN_RTX = 16


class NvidiaControlMethod(Enum):
    PYNVML = "pynvml"
    NVIDIA_SETTINGS = "nvidia_settings"
    NVAPI = "nvapi"
    NONE = "none"


class NvidiaSmiBrandProbeState(StrEnum):
    PENDING = "pending"
    TIMEOUT = "timeout"
    QUERY_FAILED = "query_failed"


@dataclass(slots=True)
class NvidiaGpuClassification:
    gpu_class: NvidiaGpuClass
    control_method: NvidiaControlMethod
    ecc_supported: bool
    name: str
    vendor_id: int
    reasoning: str
    control_reasoning: str


def normalize_gpu_name(name_value: str | bytes) -> str:
    if isinstance(name_value, bytes):
        return name_value.decode("utf-8", "ignore")
    return name_value


def read_nvml_brand(handle: NvmlDeviceHandle) -> NvmlBrandType | None:
    pynvml_module = pynvml_module_ref
    if pynvml_module is None:
        return None
    try:
        nvml_device_get_brand = pynvml_module.nvmlDeviceGetBrand
    except AttributeError:
        nvml_device_get_brand = None
    if not callable(nvml_device_get_brand):
        return None
    try:
        brand_value = nvml_device_get_brand(handle)
    except pynvml_module.NVMLError:
        return None
    except RECOVERABLE_EXCEPTIONS as exception:
        log_handled_exception(
            get_logger(LOGGER_NAME),
            exception,
            message="NVML product brand query failed (non-critical).",
            operation=OPERATION_READ_NVML_BRAND,
            level="trace",
        )
        return None
    if not is_strict_int(brand_value):
        return None
    try:
        return NvmlBrandType(brand_value)
    except ValueError:
        return None


def read_nvml_ecc_support(handle: NvmlDeviceHandle) -> bool:
    pynvml_module = pynvml_module_ref
    if pynvml_module is None:
        return False
    logger = get_logger(LOGGER_NAME)
    try:
        nvml_device_get_ecc_mode = pynvml_module.nvmlDeviceGetEccMode
    except AttributeError:
        nvml_device_get_ecc_mode = None
    if not callable(nvml_device_get_ecc_mode):
        return False
    try:
        nvml_device_get_ecc_mode(handle)
        return True
    except pynvml_module.NVMLError:
        return False
    except RECOVERABLE_EXCEPTIONS as exception:
        log_handled_exception(
            logger,
            exception,
            message="NVML ECC mode query failed (non-critical).",
            operation=OPERATION,
            level="trace",
        )
        return False


def query_nvidia_smi_ecc_support(
    device_locator: str | None, *, deadline: MonotonicDeadline
) -> bool | None:
    if device_locator is None or deadline.expired():
        return None
    resolution = acquire_gpu_executable("nvidia-smi")
    if resolution.path is None:
        return None
    result = run_argv_capture(
        [
            resolution.path,
            "--query-gpu=ecc.mode.current",
            "--format=csv,noheader",
            "-i",
            device_locator,
        ],
        timeout=5,
        deadline=deadline,
    )
    if result.return_code != 0:
        return None
    ecc_mode = result.stdout.strip().casefold()
    if ecc_mode in {"enabled", "disabled"}:
        return True
    if ecc_mode in {"n/a", "not supported"}:
        return False
    return None


def query_nvidia_smi_product_brand(
    device_locator: str | None, *, deadline: MonotonicDeadline
) -> NvmlBrandType | NvidiaSmiBrandProbeState | None:
    if device_locator is None:
        return None
    if deadline.expired():
        return NvidiaSmiBrandProbeState.TIMEOUT
    resolution = acquire_gpu_executable("nvidia-smi")
    if resolution.path is None:
        return None
    result = run_argv_capture(
        [resolution.path, "-q", "-i", device_locator],
        timeout=5,
        errors="replace",
        deadline=deadline,
    )
    if result.timed_out is True:
        return NvidiaSmiBrandProbeState.TIMEOUT
    if result.return_code != 0:
        return NvidiaSmiBrandProbeState.QUERY_FAILED
    brand_by_label: dict[str, NvmlBrandType] = {
        "geforce": NvmlBrandType.GEFORCE,
        "quadro": NvmlBrandType.QUADRO,
        "quadro rtx": NvmlBrandType.QUADRO_RTX,
        "nvidia rtx": NvmlBrandType.NVIDIA_RTX,
        "nvidia": NvmlBrandType.NVIDIA,
        "tesla": NvmlBrandType.TESLA,
        "nvidia rtx virtual workstation": NvmlBrandType.NVIDIA_VWS,
        "nvidia virtual pc": NvmlBrandType.NVIDIA_VPC,
        "nvidia virtual compute server": NvmlBrandType.NVIDIA_VCS,
        "nvs": NvmlBrandType.NVS,
        "grid": NvmlBrandType.GRID,
        "titan": NvmlBrandType.TITAN,
    }
    for line in result.stdout.splitlines():
        label, separator, value = line.partition(":")
        if separator and label.strip().casefold() == "product brand":
            return brand_by_label.get(value.strip().casefold())
    return None


def refresh_nvidia_smi_product_brand(
    gpu_caps: JSONDict, selected_gpu: JSONDict, *, deadline: MonotonicDeadline
) -> JSONDict:
    observation = query_nvidia_smi_product_brand(
        nvidia_smi_device_locator(selected_gpu), deadline=deadline
    )
    if isinstance(observation, NvidiaSmiBrandProbeState):
        gpu_caps[NVIDIA_PRODUCT_BRAND_PROBE_STATE] = observation.value
        return gpu_caps
    gpu_caps.pop(NVIDIA_PRODUCT_BRAND_PROBE_STATE, None)
    classification = gpu_caps.get("classification")
    if observation is not None and isinstance(classification, dict):
        gpu_class, _, reasoning = _classify_nvidia_gpu_class(
            brand_hint=observation, ecc_supported_hint=classification.get("ecc_supported") is True
        )
        classification["gpu_class"] = gpu_class.value
        classification["reasoning"] = reasoning
    return gpu_caps


def _classify_nvidia_gpu_class(
    *,
    brand_hint: NvmlBrandType | None,
    ecc_supported_hint: bool | None,
) -> tuple[NvidiaGpuClass, bool, str]:
    ecc_supported = bool(ecc_supported_hint)
    if brand_hint is not None:
        class_by_brand: dict[NvmlBrandType, NvidiaGpuClass] = {
            NvmlBrandType.QUADRO: NvidiaGpuClass.PROFESSIONAL,
            NvmlBrandType.TESLA: NvidiaGpuClass.PROFESSIONAL,
            NvmlBrandType.NVS: NvidiaGpuClass.PROFESSIONAL,
            NvmlBrandType.GRID: NvidiaGpuClass.PROFESSIONAL,
            NvmlBrandType.GEFORCE: NvidiaGpuClass.CONSUMER,
            NvmlBrandType.TITAN: NvidiaGpuClass.CONSUMER,
            NvmlBrandType.NVIDIA_VAPPS: NvidiaGpuClass.PROFESSIONAL,
            NvmlBrandType.NVIDIA_VPC: NvidiaGpuClass.PROFESSIONAL,
            NvmlBrandType.NVIDIA_VCS: NvidiaGpuClass.PROFESSIONAL,
            NvmlBrandType.NVIDIA_VWS: NvidiaGpuClass.PROFESSIONAL,
            NvmlBrandType.QUADRO_RTX: NvidiaGpuClass.PROFESSIONAL,
            NvmlBrandType.NVIDIA_RTX: NvidiaGpuClass.PROFESSIONAL,
            NvmlBrandType.NVIDIA: NvidiaGpuClass.PROFESSIONAL,
            NvmlBrandType.GEFORCE_RTX: NvidiaGpuClass.CONSUMER,
            NvmlBrandType.TITAN_RTX: NvidiaGpuClass.CONSUMER,
        }
        gpu_class = class_by_brand.get(brand_hint)
        if gpu_class is not None:
            return (gpu_class, ecc_supported, f"Driver-reported product brand: {brand_hint.name}")
    if ecc_supported:
        return (NvidiaGpuClass.PROFESSIONAL, True, "ECC memory support detected")
    return (NvidiaGpuClass.UNKNOWN, False, "No classifying product brand or ECC support reported")


def resolve_nvidia_control_method(
    *,
    runtime_platform: RuntimePlatformViewProtocol | None = None,
    nvidia_settings_available: bool = False,
    nvml_available: bool = True,
    nvapi_available: bool = False,
) -> tuple[NvidiaControlMethod, str]:
    effective_platform = (
        runtime_platform if runtime_platform is not None else get_runtime_platform()
    )
    if effective_platform.is_windows and nvapi_available:
        return (NvidiaControlMethod.NVAPI, "NvAPI configured for deferred Windows control")
    if effective_platform.is_linux and nvidia_settings_available:
        return (
            NvidiaControlMethod.NVIDIA_SETTINGS,
            "Linux NVIDIA GPU with nvidia-settings available",
        )
    if nvml_available:
        return (NvidiaControlMethod.PYNVML, "NVML available")
    return (NvidiaControlMethod.NONE, "No supported NVIDIA control backend available")


def classify_nvidia_gpu(
    name: str,
    vendor_id: int = 0,
    *,
    brand_hint: NvmlBrandType | None = None,
    ecc_supported_hint: bool | None = None,
    runtime_platform: RuntimePlatformViewProtocol | None = None,
    nvidia_settings_available: bool = False,
    nvml_available: bool = True,
    nvapi_available: bool = False,
) -> NvidiaGpuClassification:
    gpu_class, ecc_supported, reasoning = _classify_nvidia_gpu_class(
        brand_hint=brand_hint,
        ecc_supported_hint=ecc_supported_hint,
    )
    control_method, control_reasoning = resolve_nvidia_control_method(
        runtime_platform=runtime_platform,
        nvidia_settings_available=nvidia_settings_available,
        nvml_available=nvml_available,
        nvapi_available=nvapi_available,
    )
    return NvidiaGpuClassification(
        gpu_class=gpu_class,
        control_method=control_method,
        ecc_supported=ecc_supported,
        name=name,
        vendor_id=vendor_id,
        reasoning=reasoning,
        control_reasoning=control_reasoning,
    )
