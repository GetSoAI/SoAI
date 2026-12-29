/* SoAI - Sidebar visibility for workspaces requiring initial model setup [frontend/assets/ts/core/layout/sidebar/modelDependentNavigation.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import type { SidebarConfigEntry } from '@core/layout/sidebar/view.ts';
import { isModelWorkspace, readInitialModelSetupPending } from '@core/models/initialModelSetup.ts';
import { getStreamResources, getStreamSubscriptions } from '@core/realtime/streammanager/public.ts';
import { WEBUI_MODEL_SETUP } from '@core/realtime/streammanager/resources/ids.ts';
import { errorHandler } from '@core/errorHandler.ts';
import { ensureError } from '@core/errors/coerce.ts';
import { LifecycleScope } from '@core/lifecycle/lifecycleScope.ts';
import type { JsonValue } from '@core/types/jsonValues.ts';

type SidebarModelDependentNavigationHost = {
    refreshSidebar: (options?: { syncRoute?: boolean }) => Promise<void>;
};

const shouldHideModelWorkspaces = (pending: JsonValue): boolean => pending !== false;

class SidebarModelDependentNavigationGate {
    readonly #host: SidebarModelDependentNavigationHost;
    readonly #scope = new LifecycleScope();
    #unsubscribe: (() => void) | null = null;

    constructor(host: SidebarModelDependentNavigationHost) {
        this.#host = host;
    }

    async initialize(): Promise<void> {
        this.dispose();
        const lifetime = this.#scope.begin();
        await readInitialModelSetupPending(lifetime.signal).catch((error) => {
            if (lifetime.signal.aborted) return null;
            throw error;
        });
        if (!this.#scope.isCurrent(lifetime)) return;
        let hidden = shouldHideModelWorkspaces(getStreamResources().getResource(WEBUI_MODEL_SETUP));
        this.#unsubscribe = getStreamSubscriptions().subscribeResourceState(WEBUI_MODEL_SETUP, (snapshot) => {
            const nextHidden = shouldHideModelWorkspaces(snapshot.value);
            if (nextHidden === hidden) return;
            hidden = nextHidden;
            this.#host.refreshSidebar({ syncRoute: true }).catch((error) => {
                if (this.#scope.isCurrent(lifetime)) errorHandler.warn('Sidebar', 'Model setup visibility refresh failed', ensureError(error));
            });
        });
    }

    dispose(): void {
        this.#scope.abort('sidebar-disposed');
        this.#unsubscribe?.();
        this.#unsubscribe = null;
    }

    filterEntries(entries: SidebarConfigEntry[], grants?: ReadonlySet<string>): SidebarConfigEntry[] {
        return shouldHideModelWorkspaces(getStreamResources().getResource(WEBUI_MODEL_SETUP)) ? entries.filter((entry) => !isModelWorkspace(entry.id, grants)) : entries;
    }
}

export { SidebarModelDependentNavigationGate };
