/* SoAI - First model or provider setup for workspace navigation [frontend/assets/ts/core/models/initialModelSetup.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { TIMEOUTS } from '@core/constants.ts';
import { throwIfAborted } from '@core/errors/abort.ts';
import { isBoolean } from '@core/typeGuards.ts';
import { waitForResourceSnapshot } from '@core/realtime/resourceSnapshotWait.ts';
import { getStreamRuntime } from '@core/realtime/streammanager/public.ts';
import { WEBUI_MODEL_SETUP } from '@core/realtime/streammanager/resources/ids.ts';

const SETUP_SNAPSHOT_TIMEOUT_MESSAGE = 'Initial model setup is still being reconciled';

const isModelWorkspace = (component: string | undefined, grants?: ReadonlySet<string> | null): boolean => (component === 'chat' && !grants?.has('PEOPLE_CHAT')) || component === 'automation' || component === 'studio' || component === 'translate';

const readInitialModelSetupPending = async (signal?: AbortSignal): Promise<boolean | null> => {
    throwIfAborted(signal);
    const { resources, subscriptions } = getStreamRuntime();
    const retained = resources.getResource(WEBUI_MODEL_SETUP);
    if (retained !== null) return retained;
    try {
        await waitForResourceSnapshot({
            host: {
                getResource: (name) => resources.getResource(name, { state: true }),
                subscribe: (name, listener, options) => subscriptions.subscribeResourceState(name, listener, options),
                extract: (value) => (isBoolean(value) ? value : null)
            },
            signal: signal ?? null,
            resourceName: WEBUI_MODEL_SETUP,
            timeoutMs: TIMEOUTS.INITIAL_MODEL_SETUP,
            timeoutMessage: SETUP_SNAPSHOT_TIMEOUT_MESSAGE,
            logContext: 'Model setup'
        });
    } catch (error) {
        throwIfAborted(signal);
        if (!(error instanceof Error) || error.message !== SETUP_SNAPSHOT_TIMEOUT_MESSAGE) throw error;
    }
    return resources.getResource(WEBUI_MODEL_SETUP);
};

export { isModelWorkspace, readInitialModelSetupPending };
