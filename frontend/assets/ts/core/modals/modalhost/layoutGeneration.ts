/* SoAI - Shared modals layout generation [frontend/assets/ts/core/modals/modalhost/layoutGeneration.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import type { ModalHostState } from '@core/modals/modalhost/contracts.ts';

const advanceModalLayoutGeneration = (state: ModalHostState, modalId: string): number => {
    const generation = (state.layoutGenerations.get(modalId) ?? 0) + 1;
    state.layoutGenerations.set(modalId, generation);
    return generation;
};

const isModalLayoutCurrent = (state: ModalHostState, modalId: string, generation: number): boolean => {
    return state.layoutGenerations.get(modalId) === generation && state.activeStack.includes(modalId);
};

export { advanceModalLayoutGeneration, isModalLayoutCurrent };
