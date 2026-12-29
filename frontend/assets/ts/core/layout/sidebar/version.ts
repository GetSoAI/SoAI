/* SoAI - Shared layout version [frontend/assets/ts/core/layout/sidebar/version.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { terminateHandledPromise } from '@core/primitives/terminateHandledPromise.ts';
import { requireConnectionStatus, type ConnectionEvent } from '@core/connectionstatus/public.ts';
import { dom } from '@core/dom/dom.ts';
import { errorHandler } from '@core/errorHandler.ts';
import { isFunction, isObject } from '@core/typeGuards.ts';
import { getApiClient } from '@core/api/service.ts';
import { LifecycleScope } from '@core/lifecycle/lifecycleScope.ts';
import { ensureError } from '@core/errors/coerce.ts';
import { ARIA_HIDDEN_ATTR, STYLE_OPACITY } from '@core/layout/sidebar/dom.ts';
import { extractSidebarVersionFromSystemInfo, normalizeSidebarVersionValue } from '@core/layout/sidebar/mappers.ts';

type SidebarVersionDomRefKey = 'logoLarge' | 'logoSmall' | 'versionSmall' | 'versionLarge';

interface SidebarVersionHost {
    isCollapsed: () => boolean;
    getDomRef: (key: SidebarVersionDomRefKey) => HTMLElement | null;
}

class SidebarVersionController {
    readonly #host: SidebarVersionHost;
    readonly #sourcesScope = new LifecycleScope();

    #systemVersion: string | null = null;
    #versionTask: Promise<void> | null = null;
    #systemInfoUnsubscribe: (() => void) | null = null;

    constructor(host: SidebarVersionHost) {
        this.#host = host;
    }

    destroy(): void {
        this.#sourcesScope.abort('sidebar-version-destroyed');
        this.clearSystemInfoSubscription();
        this.#versionTask = null;
        this.#systemVersion = null;
    }

    refreshVisibility(): void {
        const smallMode = this.#host.isCollapsed();

        const updateVisibility = (element: HTMLElement | null, visible: boolean): void => {
            if (element) {
                dom.setData(element, 'visible', String(visible));
                dom.setAttribute(element, ARIA_HIDDEN_ATTR, String(!visible));
            }
        };

        updateVisibility(this.#host.getDomRef('logoLarge'), !smallMode);
        updateVisibility(this.#host.getDomRef('logoSmall'), smallMode);

        this.updateVersionVisibility(smallMode);
    }

    async initializeSources(): Promise<void> {
        if (this.#versionTask) return this.#versionTask;
        this.clearSystemInfoSubscription();
        const lifetime = this.#sourcesScope.begin('sidebar-version-refresh');
        const task = (async (): Promise<void> => {
            await Promise.allSettled([this.#fetchVersion(lifetime.signal), this.#setupSystemInfoListener(lifetime.signal)]);
        })();
        terminateHandledPromise(
            task.finally(() => {
                if (this.#versionTask === task) this.#versionTask = null;
            })
        );
        this.#versionTask = task;
        return task;
    }

    async #fetchVersion(signal: AbortSignal): Promise<void> {
        try {
            const health = await getApiClient().system.health({ signal });
            if (signal.aborted) return;
            this.applySystemVersion(health.version);
        } catch (error) {
            if (signal.aborted) return;
            const runtimeError = ensureError(error);
            errorHandler.debug('Sidebar', 'Version fetch failed', runtimeError);
        }
    }

    async #setupSystemInfoListener(signal: AbortSignal): Promise<void> {
        if (this.#systemInfoUnsubscribe) return;
        try {
            const connectionStatus = requireConnectionStatus();
            if (!isFunction(connectionStatus.subscribe)) return;
            const handler = (eventValue: ConnectionEvent): void => {
                if (!signal.aborted && isObject(eventValue.systemInfo)) {
                    this.applySystemVersion(extractSidebarVersionFromSystemInfo(eventValue.systemInfo));
                }
            };
            const unsubscribe = connectionStatus.subscribe(handler, { emitCurrent: true });
            if (isFunction(unsubscribe)) {
                if (signal.aborted) unsubscribe();
                else this.#systemInfoUnsubscribe = unsubscribe;
            }

            if (!signal.aborted && isFunction(connectionStatus.getSnapshot)) {
                const snapshot = connectionStatus.getSnapshot();
                if (snapshot !== null && isObject(snapshot.systemInfo)) {
                    this.applySystemVersion(extractSidebarVersionFromSystemInfo(snapshot.systemInfo));
                }
            }
        } catch (error) {
            const runtimeError = ensureError(error);
            errorHandler.debug('Sidebar', 'System info listener setup failed', runtimeError);
        }
    }

    clearSystemInfoSubscription(): void {
        if (!this.#systemInfoUnsubscribe) return;
        try {
            this.#systemInfoUnsubscribe();
        } catch (error) {
            const runtimeError = ensureError(error);
            errorHandler.debug('Sidebar', 'System info monitor cleanup failed', runtimeError);
        }
        this.#systemInfoUnsubscribe = null;
    }

    applySystemVersion(version: string | null): void {
        const normalized = normalizeSidebarVersionValue(version);
        if (normalized && normalized !== this.#systemVersion) {
            this.#systemVersion = normalized;
            this.refreshVisibility();
        }
    }

    updateVersionVisibility(smallMode: boolean): void {
        if (!this.#systemVersion) return;
        const text = `SoAI v${this.#systemVersion}`;
        const small = this.#host.getDomRef('versionSmall');
        const large = this.#host.getDomRef('versionLarge');
        const set = (element: HTMLElement | null, visible: boolean): void => {
            if (element) {
                dom.setText(element, text);
                dom.toggleClass(element, 'u-hidden', !visible);
                dom.setStyle(element, STYLE_OPACITY, visible ? '0.7' : '0');
                dom.setAttribute(element, ARIA_HIDDEN_ATTR, String(!visible));
            }
        };
        set(small, smallMode);
        set(large, !smallMode);
    }
}

export { SidebarVersionController };
export type { SidebarVersionDomRefKey, SidebarVersionHost };
