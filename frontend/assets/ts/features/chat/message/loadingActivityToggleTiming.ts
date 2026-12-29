/* SoAI - Chat feature loading activity toggle timing [frontend/assets/ts/features/chat/message/loadingActivityToggleTiming.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { getRequestAnimationFrame } from '@core/environment/public.ts';

const waitForAnimationFrame = (element: HTMLElement, callback: () => void): void => {
    if (element.ownerDocument.defaultView === null) {
        throw new Error('Document window is required for loading activity timing');
    }
    getRequestAnimationFrame()(callback);
};

export { waitForAnimationFrame };
