/* SoAI - Stream protocol type declarations [frontend/assets/ts/core/types/streamTypes.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import type { JsonObject, JsonValue } from '@core/types/jsonValues.ts';

export type { ModelData } from '@core/types/modelTypes.ts';

export type GpuSlotSettings = JsonObject & { powerLimit?: number | 'auto' | null; coreClock?: number | 'auto' | null; memClock?: number | 'auto' | null; fanSpeed?: number | 'auto' | null; resetClocks?: boolean };
export type GpuSlotFieldModes = JsonObject & { powerLimit?: 'auto' | 'manual'; coreClock?: 'auto' | 'manual'; memClock?: 'auto' | 'manual'; fanSpeed?: 'auto' | 'manual' };
export type GpuSlotSavedState = JsonObject & { settings: GpuSlotSettings; fieldModes: GpuSlotFieldModes; savedAt?: string; lastAppliedAt?: string | null; signature?: string };
export type GpuRecoveredProfile = JsonObject & { id: string; sourceDeviceId: string; sourceSlot: string; profile: GpuSlotSavedState | null; original: JsonValue };
export type GpuSlotReconciliation = JsonObject & { bootConflict: boolean; recoveredProfiles: GpuRecoveredProfile[] };
export type GpuSlotBootState = JsonObject & { enabled: boolean; slot: string | null; appliedSignature: string | null; appliedAt: string | null };
export type GpuSlotCurrentSetting = JsonObject & { value: number; defaultValue?: number; isDefault?: boolean };
export type GpuSlotLiveState = JsonObject & { deviceId: string; currentSettings: Record<string, GpuSlotCurrentSetting>; bootState: GpuSlotBootState; bootEnabled: boolean; bootSlot: string | null; activeSlot: string | null; activeSignature: string | null; activeAppliedAt: string | null };
export type GpuSlotDevice = JsonObject & {
    deviceId: string;
    name: string | null;
    gpuIndex: number | null;
    fieldModes?: GpuSlotFieldModes;
    appliedSettings?: GpuSlotSettings;
    slots: Record<string, GpuSlotSavedState>;
    boot: GpuSlotBootState;
    live: GpuSlotLiveState;
    reconciliation?: GpuSlotReconciliation;
};

export interface StreamActionHandlers {
    onUpdate?: (data: JsonValue) => void;
    onProgress?: (data: JsonValue) => void;
    onComplete?: (data: JsonValue) => void;
    onStreamError?: (data: JsonValue) => void;
    onError?: (error: Error) => void;
}

export interface BundleDefinitionConfig {
    resources: Record<string, string>;
    stateKey?: string;
    streams?: string[];
}

export interface ConnectionStatusEvent {
    eventType?: string;
    connected?: boolean;
}

export interface ConnectionService {
    subscribe?: (callback: (event: ConnectionStatusEvent) => void, options?: { emitCurrent?: boolean }) => () => void;
}

export interface ErrorWithName {
    name?: string;
    message?: string;
}

export type GpuSlotWarning = JsonObject & { type: string; deviceIds: string[]; message: string };
export type GpuSlotsBuilderResult = JsonObject & {
    version: number | null;
    byDeviceId: Record<string, GpuSlotDevice>;
    byIndex: Record<number, GpuSlotDevice>;
    warnings: GpuSlotWarning | null;
    error: { code?: string; message?: string } | null;
};
