/* SoAI - Tasks feature task manager store contracts [frontend/assets/ts/features/tasks/taskmanagerstore/contracts.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import type { JsonValue } from '@core/types/jsonValues.ts';
import type { OperationDefinition, OperationEntry, PluginEntry } from '@features/tasks/taskmanager/taskManagerModels.ts';
import type { TaskManagerStreamManager } from '@features/tasks/taskmanager/taskManagerTypes.ts';

import type { DisposableResource } from '@core/resourcetracker/types.ts';
import type { TaskManagerStoreState } from '@features/tasks/taskmanagerstore/state.ts';

interface TaskManagerStoreDependencies {
    stream: TaskManagerStreamManager;
}

interface PluginUpdateContext {
    pluginKey: (source: PluginEntry | string | null | undefined) => string | null;
}

interface OperationEventContext {
    getDefinition: (type: string | null | undefined) => OperationDefinition | null;
    getPluginKey: (name: string | null | undefined) => string | null;
    getExistingOperation: (id: string) => OperationEntry | null;
    normalizeProgress: (value: JsonValue | null | undefined) => number | null;
}

interface TaskManagerStoreEffectContext {
    state: TaskManagerStoreState;
    dependencies: TaskManagerStoreDependencies;
    pluginKey: (source: PluginEntry | string | null | undefined) => string | null;
    isActiveStatus: (status: string | null | undefined) => boolean;
    getOperationDefinition: (type: string | null | undefined) => OperationDefinition | null;
    normalizeProgress: (value: JsonValue | null | undefined) => number | null;
    isCurrentLifecycle: () => boolean;
    notify: () => void;
    trackDisposable: <T extends DisposableResource>(resource: T, onDispose?: ((resource: T) => void) | undefined) => void;
    untrackOperationSubscription: (unsubscribe: (() => void) | null | undefined) => void;
}

export type { OperationEventContext, PluginUpdateContext, TaskManagerStoreDependencies, TaskManagerStoreEffectContext };
