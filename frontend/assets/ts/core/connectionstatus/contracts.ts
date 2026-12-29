/* SoAI - Shared frontend connection status boundary contracts [frontend/assets/ts/core/connectionstatus/contracts.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

interface MaintenanceState {
    active: boolean;
    pausesTransport: boolean;
}

interface SubscribeConnectionOptions {
    emitCurrent?: boolean;
}

interface HoldOptions {
    timeoutMs?: number;
}

interface InitialSnapshotOptions {
    timeout?: number;
}

export type { MaintenanceState, SubscribeConnectionOptions, HoldOptions, InitialSnapshotOptions };
