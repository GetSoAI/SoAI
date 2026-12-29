/* SoAI - Browser signals that a waiting reconnect can run now [frontend/assets/ts/core/websocketclient/connectionReturn.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { bindWindowReactivation } from '@core/dom/windowReactivation.ts';
import { getWindow } from '@core/environment/public.ts';

interface ConnectionReturnHandlers {
    networkRestored: () => void;
    windowReactivated: () => void;
}

const bindConnectionReturn = ({ networkRestored, windowReactivated }: ConnectionReturnHandlers): (() => void) => {
    const events = new AbortController();
    getWindow().addEventListener('online', networkRestored, { signal: events.signal });
    const releaseReactivation = bindWindowReactivation(windowReactivated);
    return () => {
        events.abort();
        releaseReactivation();
    };
};

export { bindConnectionReturn };
