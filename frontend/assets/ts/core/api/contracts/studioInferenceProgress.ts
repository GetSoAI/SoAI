/* SoAI - Measured Studio inference progress contract [frontend/assets/ts/core/api/contracts/studioInferenceProgress.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { isJsonObject, type JsonValue } from '@core/types/jsonValues.ts';

type StudioInferenceProgress = { outputIndex: number; revision: number; converting?: true } & ({ completedSteps: number; totalSteps: number } | { completedSteps: null; totalSteps: null });

const isNonNegativeSafeInteger = (value: JsonValue | undefined): value is number => typeof value === 'number' && Number.isSafeInteger(value) && value >= 0;

const readStudioInferenceProgress = (value: JsonValue | undefined): StudioInferenceProgress | null => {
    if (!isJsonObject(value)) return null;
    const outputIndex = value['output_index'];
    const revision = value['revision'];
    const completedSteps = value['completed_steps'];
    const totalSteps = value['total_steps'];
    const converting = value['converting'];
    if (converting !== undefined && (converting !== true || completedSteps !== null || totalSteps !== null)) return null;
    if (!isNonNegativeSafeInteger(outputIndex) || !isNonNegativeSafeInteger(revision)) return null;
    if (completedSteps === null && totalSteps === null) return { outputIndex, revision, completedSteps, totalSteps, ...(converting === true ? { converting } : {}) };
    if (!isNonNegativeSafeInteger(completedSteps) || !isNonNegativeSafeInteger(totalSteps) || completedSteps === 0 || completedSteps > totalSteps || totalSteps > 2 ** 31 - 1) return null;
    return { outputIndex, revision, completedSteps, totalSteps };
};

export { readStudioInferenceProgress };
export type { StudioInferenceProgress };
