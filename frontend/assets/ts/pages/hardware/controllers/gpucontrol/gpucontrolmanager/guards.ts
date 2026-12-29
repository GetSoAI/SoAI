/* SoAI - Hardware page GPU control manager validation [frontend/assets/ts/pages/hardware/controllers/gpucontrol/gpucontrolmanager/guards.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import type { JsonValue } from '@core/types/jsonValues.ts';
import { isObject } from '@core/typeGuards.ts';
import { GPU_CONTROLS_CONFIG, GPU_SLIDER_CONFIG } from '@pages/hardware/controllers/gpucontrol/gpuControlConfig.ts';
import { resolveClockDomain } from '@pages/hardware/controllers/gpucontrol/gpuClockDomain.ts';
import type { GpuCapabilities, GpuCapabilitiesByIndex, GpuCapabilityControlInfo, GpuClockCapabilityInfo } from '@core/realtime/streammanager/resources/gpuCapabilitiesContracts.ts';
import type { GpuControlType, GpuSettingKey } from '@pages/hardware/controllers/gpucontrol/gpuControlTypes.ts';

type GpuCapabilityActionableCandidate = GpuCapabilityControlInfo | GpuClockCapabilityInfo;

const CONTROL_TYPE_BY_SETTING_KEY: Record<GpuSettingKey, GpuControlType> = {
    powerLimit: 'power',
    coreClock: 'core',
    memClock: 'memory',
    fanSpeed: 'fan'
};

export const isGpuControlType = (value: JsonValue): value is GpuControlType => {
    return value === 'power' || value === 'core' || value === 'memory' || value === 'fan';
};

export const isGpuCapabilityActionable = (value: GpuCapabilityActionableCandidate | null | undefined, type: GpuControlType, mode?: 'auto' | 'manual'): boolean => {
    if (!isObject(value)) {
        return false;
    }
    const controlBackend = value.controlBackend;
    const numericSupported = value.numericSupported !== false;
    const autoSupported = value.autoSupported !== false;
    const modeSupported = mode === 'manual' ? numericSupported : mode === 'auto' ? autoSupported : numericSupported || autoSupported;
    return value.supported === true && typeof controlBackend === 'string' && controlBackend.trim().length > 0 && modeSupported && ((type !== 'core' && type !== 'memory') || resolveClockDomain(value).type !== 'invalid');
};

export const hasActionableGpuControls = (capabilities: GpuCapabilities | null | undefined): boolean => {
    return !!capabilities && GPU_SLIDER_CONFIG.some(({ capabilityKey, type }) => isGpuCapabilityActionable(capabilities[capabilityKey], type));
};

export const isControlSupported = (capabilitiesByIndex: GpuCapabilitiesByIndex | null, index: string | number, type: string, mode?: 'auto' | 'manual'): boolean => {
    if (!isGpuControlType(type)) {
        return false;
    }

    const capabilityKey = GPU_CONTROLS_CONFIG[type].capabilityKey;
    if (!capabilityKey) {
        return false;
    }

    const caps = capabilitiesByIndex?.[String(index)];
    const info = caps?.[capabilityKey];
    if (!info || !isObject(info)) {
        return false;
    }

    return isGpuCapabilityActionable(info, type, mode);
};

export const isGpuSettingSupported = (capabilitiesByIndex: GpuCapabilitiesByIndex | null, index: string | number, key: GpuSettingKey, mode?: 'auto' | 'manual'): boolean => {
    return isControlSupported(capabilitiesByIndex, index, CONTROL_TYPE_BY_SETTING_KEY[key], mode);
};
