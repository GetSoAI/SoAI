/* SoAI - Plugins page stats controller [frontend/assets/ts/pages/plugins/controllers/pluginsStatsController.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { setPresenceHidden } from '@core/animations/presence/public.ts';
import { i18n } from '@core/i18n/index.ts';
import type { PluginRecord } from '@core/types/pluginTypes.ts';
import type { LatestUsageResource } from '@core/realtime/streammanager/resources/latestUsageResource.ts';
import { PLUGINS_ACTION_STOP_ALL } from '@features/plugins/public.ts';
import type { PageDomOwnerHost } from '@core/routing/pages/basepagecore/PageDom.ts';

interface PluginsStatsControllerHost extends PageDomOwnerHost {
    getCollectionPlugins(): PluginRecord[] | null;
    isPluginActive(plugin: PluginRecord): boolean;
    isPluginStoppable(plugin: PluginRecord): boolean;
    getMaxConcurrentPlugins(): number | null;
    findPlugin(pluginName: string): PluginRecord | null;
    formatPluginName(name: string): string;
    updateHeaderStat(id: string, key: string, value: number | string): void;
    queueResponsiveLayoutUpdate(): void;
}

class PluginsStatsController {
    readonly #host: PluginsStatsControllerHost;
    #currentLatestUsage: LatestUsageResource | null = null;
    #lastUsedSignature: string | null = null;
    readonly #headerSignatures = new Map<string, string>();

    constructor(host: PluginsStatsControllerHost) {
        this.#host = host;
    }

    updateStats(): void {
        const plugins = this.#host.getCollectionPlugins();
        if (!plugins) {
            return;
        }
        let active = 0;
        let persistent = 0;
        for (const plugin of plugins) {
            if (this.#host.isPluginActive(plugin)) {
                active += 1;
            }
            if (plugin.isPersistent) {
                persistent += 1;
            }
        }
        const stats = {
            total: plugins.length,
            active,
            persistent,
            concurrent: this.#host.getMaxConcurrentPlugins()
        };
        const concurrent = Number.isFinite(stats.concurrent) && stats.concurrent !== null ? stats.concurrent : null;
        const displayedStats = [
            { id: 'total-plugins', label: i18n.plural('plugins.stats.totalPlugins', stats.total, {}), value: stats.total },
            { id: 'active-plugins', label: i18n.plural('plugins.stats.activePlugins', stats.active, {}), value: stats.active },
            { id: 'persistent-plugins', label: i18n.plural('plugins.stats.persistentPlugins', stats.persistent, {}), value: stats.persistent },
            { id: 'max-concurrent-plugins', label: concurrent === null ? i18n.t('plugins.stats.concurrentPlugins.plural') : i18n.plural('plugins.stats.concurrentPlugins', concurrent, {}), value: concurrent ?? i18n.t('common.notAvailableShort') }
        ];
        let presentationChanged = false;
        for (const displayed of displayedStats) {
            const signature = `${displayed.label}\n${displayed.value}`;
            if (this.#headerSignatures.get(displayed.id) === signature) continue;
            this.#headerSignatures.set(displayed.id, signature);
            this.#host.updateHeaderStat(displayed.id, displayed.label, displayed.value);
            presentationChanged = true;
        }
        this.updateStopAllButtonVisibility();
        if (this.#applyLastUsedStat()) presentationChanged = true;
        if (presentationChanged) this.#host.queueResponsiveLayoutUpdate();
    }

    #applyLastUsedStat(latestUsage?: LatestUsageResource): boolean {
        if (latestUsage !== undefined) this.#currentLatestUsage = latestUsage;
        const identity = this.#currentLatestUsage?.identity ?? null;
        const plugin = identity ? this.#host.findPlugin(identity) : null;
        const displayName = plugin ? String(plugin.displayName || plugin.name || '').trim() : '';
        const value = displayName ? this.#host.formatPluginName(displayName) : identity ? this.#host.formatPluginName(identity) : i18n.t('common.notAvailableShort');
        const label = i18n.t('plugins.stats.lastUsedPlugin');
        const signature = `${label}\n${value}`;
        if (signature === this.#lastUsedSignature) return false;
        this.#lastUsedSignature = signature;
        this.#host.updateHeaderStat('last-used-plugin', label, value);
        return true;
    }

    updateLastUsedStat(latestUsage?: LatestUsageResource): void {
        if (this.#applyLastUsedStat(latestUsage)) this.#host.queueResponsiveLayoutUpdate();
    }

    updateStopAllButtonVisibility(): void {
        const stopAllButton = this.#host.pageDom.optional(PLUGINS_ACTION_STOP_ALL);
        if (!(stopAllButton instanceof HTMLButtonElement)) return;
        const hasStoppable = this.#host.getCollectionPlugins()?.some((plugin) => this.#host.isPluginStoppable(plugin)) ?? false;
        setPresenceHidden(stopAllButton, !hasStoppable);
    }
}

export { PluginsStatsController };
export type { PluginsStatsControllerHost };
