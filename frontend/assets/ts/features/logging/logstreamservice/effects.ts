/* SoAI - Legacy log cache reading as passive stale state [frontend/assets/ts/features/logging/logstreamservice/effects.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import type { JsonValue } from '@core/types/jsonValues.ts';
import { isObject } from '@core/typeGuards.ts';
import type { LogEntry } from '@core/logNormalization.ts';
import type { StateManager } from '@core/state/public.ts';
import { LOG_BUNDLE_STATE_KEY, LOG_RESOURCE_NAME } from '@features/logging/logstreamservice/constants.ts';
import { updateBufferFromResolved, type LogStreamLogger, type LogStreamSubscriberState } from '@features/logging/logstreamservice/actions.ts';
import { resolveSnapshotPayload } from '@features/logging/logstreamservice/mappers.ts';
import type { SnapshotPayload } from '@features/logging/logstreamservice/types.ts';

interface SnapshotResolutionDependencies {
    normalizeLogEntry: (entry: JsonValue | null | undefined) => LogEntry;
    logger: Pick<LogStreamLogger, 'logWarn'>;
}

const restoreBufferFromState = (state: LogStreamSubscriberState, stateService: StateManager, resolveSnapshot: (payload: JsonValue | null | undefined) => SnapshotPayload | null): void => {
    const readState = (key: string): JsonValue | null | undefined => {
        const container = stateService.getTabState(key, null);
        if (!container || !isObject(container)) {
            return null;
        }
        const resource = container[LOG_RESOURCE_NAME];
        if (!resource || !isObject(resource)) {
            return null;
        }
        return resource['value'];
    };

    const resolved = resolveSnapshot(readState(LOG_BUNDLE_STATE_KEY) || readState('stream.bundle.detached'));
    if (resolved && resolved.source === state.snapshotMeta.source) {
        updateBufferFromResolved(state, resolved);
    }
};

const buildSnapshotResolver = (state: Pick<LogStreamSubscriberState, 'snapshotMeta'>, dependencies: SnapshotResolutionDependencies): ((payload: JsonValue | null | undefined) => SnapshotPayload | null) => {
    return (payload: JsonValue | null | undefined): SnapshotPayload | null =>
        resolveSnapshotPayload({
            payload,
            snapshotMeta: state.snapshotMeta,
            normalizeLogEntry: dependencies.normalizeLogEntry,
            logWarn: dependencies.logger.logWarn
        });
};

export { restoreBufferFromState, buildSnapshotResolver };
