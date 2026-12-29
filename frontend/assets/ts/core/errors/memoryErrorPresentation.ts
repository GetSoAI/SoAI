/* SoAI - Localized runtime memory exhaustion causes [frontend/assets/ts/core/errors/memoryErrorPresentation.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { i18n } from '@core/i18n/index.ts';

const resolveMemoryErrorMessage = (code: string | null): string | null => {
    switch (code) {
        case 'accelerator_memory_exhausted':
            return i18n.t('chat.stream.errors.accelerator_memory_exhausted');
        case 'system_memory_exhausted':
            return i18n.t('chat.stream.errors.system_memory_exhausted');
        default:
            return null;
    }
};

export { resolveMemoryErrorMessage };
