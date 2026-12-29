/* SoAI - Shared API validation [frontend/assets/ts/core/api/guards.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { getDiscoveryService } from '@core/discoveryservice/public.ts';
import type { DiscoveryServiceRef } from '@core/api/types/apiClient.ts';

const resolveDiscoveryService = async (): Promise<DiscoveryServiceRef> => {
    const service = getDiscoveryService();
    if (typeof service.discoverEndpoint !== 'function') {
        throw new Error('Discovery service is not available');
    }
    return service;
};

export { resolveDiscoveryService };
