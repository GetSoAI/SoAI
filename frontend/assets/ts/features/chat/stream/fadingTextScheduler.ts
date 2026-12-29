/* SoAI - Chat feature fading text scheduler [frontend/assets/ts/features/chat/stream/fadingTextScheduler.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { monotonicMs } from '@core/time/clock.ts';

interface TextCheckpoint {
    view: Window | null;
    checkpointTimer: number | null;
    nextCheckpointAt: number;
}

const clearCheckpointTimer = (state: TextCheckpoint): void => {
    if (state.checkpointTimer !== null) state.view?.clearTimeout(state.checkpointTimer);
    state.checkpointTimer = null;
};

const scheduleCheckpointTimer = (state: TextCheckpoint, onCheckpoint: () => void): void => {
    if (state.checkpointTimer !== null) return;
    const view = state.view;
    if (!view) {
        return;
    }
    const delay = Math.max(0, state.nextCheckpointAt - monotonicMs());
    state.checkpointTimer = view.setTimeout(() => {
        state.checkpointTimer = null;
        onCheckpoint();
    }, delay);
};

export { clearCheckpointTimer, scheduleCheckpointTimer };
