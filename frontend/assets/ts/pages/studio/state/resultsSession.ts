/* SoAI - Versioned per-tab Studio results record [frontend/assets/ts/pages/studio/state/resultsSession.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { isJsonObject, type JsonValue } from '@core/types/jsonValues.ts';
import { isStudioView, type StudioView } from '@pages/studio/contracts/sessionDomain.ts';

const STUDIO_TASK_PREFIX = 'soai::studio::';
const STUDIO_RESULTS_LIMIT = 64;
const STUDIO_RESULTS_RECORD_LIMIT = 16384;
const MAX_TASK_ID_LENGTH = 192;

interface StudioResultsRecord {
    readonly version: 1;
    readonly view: StudioView;
    readonly tasks: readonly string[];
    readonly batches: readonly number[];
}

const isStudioResultId = (value: JsonValue | undefined): value is string => typeof value === 'string' && value.startsWith(STUDIO_TASK_PREFIX) && value.length <= MAX_TASK_ID_LENGTH && value.length > STUDIO_TASK_PREFIX.length && !/\s/u.test(value);

const isBatchSize = (value: JsonValue): value is number => typeof value === 'number' && Number.isSafeInteger(value) && value > 0;

const readBatchSizes = (value: JsonValue | undefined, taskCount: number): readonly number[] | null => {
    if (value === undefined) return Array.from({ length: taskCount }, () => 1);
    if (!Array.isArray(value) || !value.every(isBatchSize)) return null;
    return value.reduce((total, size) => total + size, 0) === taskCount ? value : null;
};

const readStudioResults = (value: JsonValue): StudioResultsRecord | null => {
    if (!isJsonObject(value) || value['version'] !== 1 || !isStudioView(value['view'])) return null;
    const tasks = value['tasks'];
    if (!Array.isArray(tasks) || tasks.length > STUDIO_RESULTS_LIMIT || !tasks.every(isStudioResultId) || new Set(tasks).size !== tasks.length) return null;
    const batches = readBatchSizes(value['batches'], tasks.length);
    return batches === null ? null : { version: 1, view: value['view'], tasks, batches };
};

const studioResultsStorageKey = (owner: string): string => `soai.studio.results.${encodeURIComponent(owner)}`;

export { STUDIO_TASK_PREFIX, STUDIO_RESULTS_LIMIT, STUDIO_RESULTS_RECORD_LIMIT, isStudioResultId, readStudioResults, studioResultsStorageKey };
export type { StudioResultsRecord };
