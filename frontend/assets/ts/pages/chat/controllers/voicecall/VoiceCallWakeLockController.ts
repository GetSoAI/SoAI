/* SoAI - Chat voice call wake lock controller [frontend/assets/ts/pages/chat/controllers/voicecall/VoiceCallWakeLockController.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { acquireVoiceWakeLock } from '@core/environment/screenWakeLock.ts';

class VoiceCallWakeLockController {
    #release: (() => void) | null = null;

    start(): void {
        this.#release ??= acquireVoiceWakeLock();
    }

    release(): void {
        this.#release?.();
        this.#release = null;
    }
}

export { VoiceCallWakeLockController };
