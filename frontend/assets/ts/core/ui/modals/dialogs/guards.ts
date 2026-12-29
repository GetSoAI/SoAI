/* SoAI - Shared UI dialogs validation [frontend/assets/ts/core/ui/modals/dialogs/guards.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { hasFunctionProperty, isObject } from '@core/typeGuards.ts';
import type { ClipboardServiceInterface } from '@core/ui/modals/dialogs/types.ts';

const isClipboardService = <T>(value: T): value is T & ClipboardServiceInterface => {
    if (!isObject(value)) {
        return false;
    }

    return hasFunctionProperty(value, 'isSupported') && hasFunctionProperty(value, 'copyText');
};

export { isClipboardService };
