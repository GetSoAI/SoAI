/* SoAI - Shared state internal contracts [frontend/assets/ts/core/state/statusmanager/internalContracts.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import type { StatusKey, StatusStreamSnapshot } from '@core/state/statusTypes.ts';
import type { StatusDefinitions } from '@core/state/constants.ts';

interface StatusManagerState {
    definitions: StatusDefinitions;
    defaultStatus: StatusKey;
    allowedColors: string[];
    activeStatuses: Set<StatusKey>;
    errorStatuses: Set<StatusKey>;
    transitionStatuses: Set<StatusKey>;
}

interface StreamMonitorResult {
    stop: () => void;
}

type SnapshotValue = StatusStreamSnapshot['value'] | undefined;

interface StatusStreamMonitorPayload {
    snapshot: StatusStreamSnapshot;
    rawValue: SnapshotValue;
}

type ErrorLogger = (module: string, message: string, error: Error) => void;

export type { StatusManagerState, StreamMonitorResult, SnapshotValue, StatusStreamMonitorPayload, ErrorLogger };
