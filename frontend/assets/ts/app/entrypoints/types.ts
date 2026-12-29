/* SoAI - Frontend application contracts [frontend/assets/ts/app/entrypoints/types.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import type { JsonObject } from '@core/types/jsonValues.ts';

interface AppLifecycleInstance {
    bootstrap: () => Promise<void>;
    renderInitializationError: (error: Error) => void;
}

interface DetachedParameters {
    pageId: string | null;
    parameters: JsonObject;
    windowId: string;
}

interface BackendReadyOptions {
    allowDiscovery?: boolean;
}

interface EntryModule {
    startPrimaryApp: () => void | Promise<void>;
    startDetachedWindow: () => void | Promise<void>;
    releaseBootStateAfterPreloaderReveal: (release: () => void) => void;
}

export type { AppLifecycleInstance, BackendReadyOptions, DetachedParameters, EntryModule };
