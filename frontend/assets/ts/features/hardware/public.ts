/* SoAI - Hardware feature public surface [frontend/assets/ts/features/hardware/public.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

export { formatGigabytes, formatProcessCpu, formatProcessMemory, formatProcessRuntime } from '@features/hardware/Formatters.ts';
export { resolveHardwareDeviceDisplayName } from '@features/hardware/deviceNames.ts';
export { resolveTemperatureSeverity } from '@features/hardware/thermalSeverity.ts';
export type { TemperatureSeverity } from '@features/hardware/thermalSeverity.ts';
export { normalizeHistoryComponent, normalizeIdentifier } from '@features/hardware/historyIdentity.ts';
export { buildHardwareValueSeriesFromHistoryPayload } from '@features/hardware/HistorySeries.ts';
export { HistoryStateManager } from '@features/hardware/HistoryState.ts';
export type { HistorySnapshot } from '@features/hardware/HistoryState.ts';
export { METRIC_CONFIG } from '@features/hardware/Metrics.ts';
export { resolveSoAIBenchProfileLabel, resolveSoAIBenchStatusLabel } from '@features/hardware/soaibenchLabels.ts';
export { getSoAIBenchRunsForDevice, hasSoAIBenchHistoryForDevice } from '@features/hardware/soaibenchRunsIndex.ts';
export { DEFAULT_IGNORED_NETWORK_PREFIXES } from '@features/hardware/models/constants.ts';
export { buildNetworkInterfaceModels } from '@features/hardware/models/effects.ts';
export { buildVolumeModels, getCpuDevices, getGpuDevices, getGpuOptionId, isHardwareSnapshot } from '@features/hardware/models/mappers.ts';
export { resolveNetworkSpeedEntry } from '@features/hardware/models/networkSpeed.ts';
export { getWindowsNetworkInventoryStatus } from '@features/hardware/models/networkVisibility.ts';
export type { HardwareSnapshot, NetworkInterfaceModel, NetworkSpeedSnapshot, VolumeModel } from '@features/hardware/models/types.ts';
export { getNetworkLabels, buildNetworkEmptyText, buildNetworkSummaryText, createNetworkInterfaceRow, syncNetworkObservationPresentation, syncNetworkSummaryPresentation } from '@features/hardware/networkCardView.ts';
export { getStorageLabels, buildStorageSummaryText, createStorageInterfaceRow, syncStorageObservationPresentation, isStorageUnavailable } from '@features/hardware/storageCardView.ts';
export type { HardwarePageStorage } from '@features/hardware/pageStorage.ts';
export type { HardwareData } from '@features/hardware/widgets/internalContracts.ts';
export { HardwareWidgetManager } from '@features/hardware/widgets/service.ts';
export { HARDWARE_SOAIBENCH_HISTORY_MODAL_ID, HARDWARE_SOAIBENCH_RUN_MODAL_ID, HARDWARE_SYSTEM_INFO_MODAL_ID } from '@features/hardware/modals/constants.ts';
export { SystemInfoModal } from '@features/hardware/modals/systeminfomodal/service.ts';
export type { SystemInfoModalHost } from '@features/hardware/modals/systeminfomodal/types.ts';
export { SoAIBenchHistoryModal } from '@features/hardware/modals/soaibenchhistory/service.ts';
export { SoAIBenchHistoryPagePanel } from '@features/hardware/modals/soaibenchhistory/pagePanel.ts';
export { HARDWARE_SOAIBENCH_HISTORY_COPY_ACTION, HARDWARE_SOAIBENCH_HISTORY_DOWNLOAD_ACTION, HARDWARE_SOAIBENCH_HISTORY_ROW_COPY_ACTION, HARDWARE_SOAIBENCH_HISTORY_ROW_DOWNLOAD_ACTION, HARDWARE_SOAIBENCH_HISTORY_ROW_DELETE_LOCAL_ACTION, HARDWARE_SOAIBENCH_HISTORY_ROW_PUBLISH_ACTION, HARDWARE_SOAIBENCH_HISTORY_SORT_ACTION } from '@features/hardware/modals/soaibenchhistory/constants.ts';
export type { SoAIBenchHistoryModalDependencies, SoAIBenchHistoryModalHost, SoAIBenchHistoryOpenRequest } from '@features/hardware/modals/soaibenchhistory/types.ts';
export { HARDWARE_SOAIBENCH_RUN_AGAIN_ACTION, HARDWARE_SOAIBENCH_RUN_COPY_ACTION, HARDWARE_SOAIBENCH_RUN_DISMISS_ACTION, HARDWARE_SOAIBENCH_RUN_DOWNLOAD_ACTION, HARDWARE_SOAIBENCH_RUN_HISTORY_ACTION, HARDWARE_SOAIBENCH_RUN_NEW_ACTION, HARDWARE_SOAIBENCH_RUN_PICK_ACTION, HARDWARE_SOAIBENCH_RUN_PUBLISH_ACTION, HARDWARE_SOAIBENCH_RUN_RECOVER_ACTION, HARDWARE_SOAIBENCH_RUN_RETRY_ACTION, HARDWARE_SOAIBENCH_RUN_START_ACTION, HARDWARE_SOAIBENCH_RUN_STOP_ACTION } from '@features/hardware/modals/soaibenchrun/constants.ts';
export { isCertifiedSoAIBenchRun } from '@features/hardware/modals/soaibenchrun/mappers.ts';
export { SoAIBenchRunModal } from '@features/hardware/modals/soaibenchrun/service.ts';
export { SoAIBenchPublicationFlow } from '@features/hardware/soaibenchPublicationFlow.ts';
export type { SoAIBenchActivityProjection, SoAIBenchRunOpenRequest } from '@features/hardware/modals/soaibenchrun/types.ts';
