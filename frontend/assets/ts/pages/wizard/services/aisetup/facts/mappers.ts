/* SoAI - Wizard AI setup hardware facts [frontend/assets/ts/pages/wizard/services/aisetup/facts/mappers.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import type { HardwareGpuInventorySource, HardwareGpuSnapshot, HardwareSnapshotResponse } from '@core/api/contracts/hardwareContractTypes.ts';
import { HARDWARE_BRANDS, detectHardwareBrand, type HardwareBrand } from '@core/hardwareBrands.ts';
import { isGpuComputeCandidate } from '@core/hardwareSnapshot.ts';
import { toLowerCase } from '@core/normalize.ts';

const MEBIBYTE = 1024 * 1024;

interface HardwareGpuFacts {
    vramBytes: number | null;
    unifiedMemory: boolean;
    brand: HardwareBrand;
}

interface HardwareFacts {
    systemRamBytes: number | null;
    gpus: HardwareGpuFacts[];
}

const readPositive = (value: number | undefined): number | null => (value !== undefined && Number.isFinite(value) && value > 0 ? value : null);

const readGpuFacts = (gpu: HardwareGpuSnapshot): HardwareGpuFacts => {
    const memoryTotalMb = readPositive(gpu.memoryTotalMb);
    return {
        vramBytes: readPositive(gpu.memoryTotalBytes) ?? (memoryTotalMb === null ? null : memoryTotalMb * MEBIBYTE),
        unifiedMemory: toLowerCase(gpu.vendor) === 'apple' || toLowerCase(gpu.type) === 'apple',
        brand: detectHardwareBrand([gpu.vendor, gpu.type, gpu.name].filter((value) => value !== undefined).join(' '))
    };
};

const isVendorSource = (name: string): name is HardwareBrand => HARDWARE_BRANDS.some((brand) => brand === name);

const isSourceComplete = (source: HardwareGpuInventorySource): boolean => source.state === 'observed' || source.state === 'unknown';

const isPhysicalInventoryObserved = (sources: Readonly<Record<string, HardwareGpuInventorySource>>): boolean => {
    const windowsInventory = sources['setupapi'] ?? sources['cim'];
    if (windowsInventory !== undefined) return windowsInventory.state === 'observed';
    return Object.entries(sources).some(([name, source]) => !isVendorSource(name) && source.state === 'observed');
};

const readUnqueryableVendors = (snapshot: HardwareSnapshotResponse | null): ReadonlySet<HardwareBrand> => {
    const sources = snapshot?.gpu?.inventorySources;
    if (sources === undefined || !isPhysicalInventoryObserved(sources)) return new Set();
    return new Set(Object.entries(sources).flatMap(([name, source]) => (isVendorSource(name) && !isSourceComplete(source) ? [name] : [])));
};

const readHardwareFacts = (snapshot: HardwareSnapshotResponse | null): HardwareFacts => {
    const unqueryableVendors = readUnqueryableVendors(snapshot);
    return {
        systemRamBytes: readPositive(snapshot?.memory?.totalBytes),
        gpus: (snapshot?.gpu?.gpus ?? [])
            .filter(isGpuComputeCandidate)
            .map(readGpuFacts)
            .filter((gpu) => !unqueryableVendors.has(gpu.brand))
    };
};

const hardwareFactsRequireRetry = (snapshot: HardwareSnapshotResponse | null): boolean => {
    if (snapshot === null || snapshot.gpu === undefined) return true;
    const memoryStatus = snapshot.componentStatus?.['memory']?.status;
    if (snapshot.memory === undefined && memoryStatus !== 'unavailable') return true;
    if (memoryStatus === 'stale' || memoryStatus === 'disconnected' || memoryStatus === 'partial' || (memoryStatus === 'unavailable' && readPositive(snapshot.memory?.totalBytes) !== null)) return true;
    const gpuStatus = snapshot.componentStatus?.['gpu']?.status;
    const unqueryableVendors = readUnqueryableVendors(snapshot);
    if (gpuStatus === 'stale' || gpuStatus === 'disconnected' || (gpuStatus === 'partial' && unqueryableVendors.size === 0) || (gpuStatus === 'unavailable' && snapshot.gpu.gpus.length > 0)) return true;
    return Object.entries(snapshot.gpu.inventorySources ?? {}).some(([name, source]) => !(isVendorSource(name) && unqueryableVendors.has(name)) && !isSourceComplete(source));
};

export { hardwareFactsRequireRetry, readHardwareFacts };
export type { HardwareFacts, HardwareGpuFacts };
