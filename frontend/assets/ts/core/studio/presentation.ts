/* SoAI - Shared Studio generation labels [frontend/assets/ts/core/studio/presentation.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { getRouteRegistry } from '@core/routeregistry/service.ts';
import { i18n } from '@core/i18n/index.ts';

export const hasStudioRoute = (): boolean => getRouteRegistry()['studio'] !== undefined;

export const resolveStudioTitle = (title: string | null, operation: string | null): string => {
    if (title !== null) return title;
    switch (operation) {
        case 'image_generation':
            return i18n.t('studio.generate');
        case 'image_edit':
            return i18n.t('studio.edit');
        case 'image_upscale':
            return i18n.t('studio.upscale');
        default:
            return i18n.t('studio.title');
    }
};
