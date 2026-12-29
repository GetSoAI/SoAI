/* SoAI - MCP settings feature manager [frontend/assets/ts/features/settings/mcp/McpManager.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import type { SaveUnitResult } from '@core/save/public.ts';
import { toTrustedUiHtml, type TrustedHtml } from '@core/security/public.ts';
import { requireNonNegativeIntegerDataAttribute, requireTrimmedDataAttribute } from '@core/dom/attributes.ts';
import { errorHandler } from '@core/errorHandler.ts';
import { ensureError } from '@core/errors/coerce.ts';
import { i18n } from '@core/i18n/index.ts';
import { terminateHandledPromise } from '@core/primitives/terminateHandledPromise.ts';
import { requireButtonElement, requireSelectElement } from '@core/dom/typedElements.ts';
import { UI_IDS } from '@features/settings/contracts/SettingsPageSupport.ts';
import { deepEqual } from '@core/primitives/equality.ts';
import { getCurrentLocale } from '@core/languageservice/service.ts';
import { getResolvedLocalizationLocale } from '@core/localization/public.ts';
import type { McpDataBundle } from '@core/mcp/contracts.ts';
import { dom } from '@core/dom/dom.ts';
import { SettingsSectionLifecycle } from '@features/settings/sectionLifecycle.ts';
import { createSettingsCapabilityAvailability, markSettingsCapabilityFailed, markSettingsCapabilityReady, renderSettingsCapabilityNotice, settleSettingsCapability, type SettingsCapabilityAvailability } from '@features/settings/capabilityAvailability.ts';
import { McpAccessTokensManager } from '@features/settings/mcp/mcpAccessTokens.ts';
import { McpConnectionsManager } from '@features/settings/mcp/mcpConnections.ts';
import { bindMcpContainerHandlers } from '@features/settings/mcp/mcpContainerHandlersController.ts';
import { syncMcpFormDefaultsToCurrent } from '@features/settings/mcp/mcpFormDefaultsSyncController.ts';
import { McpInteractionsManager } from '@features/settings/mcp/mcpInteractions.ts';
import type { McpManagerDependencies, McpManagerHost } from '@features/settings/mcp/mcpManagerTypes.ts';
import { bindMcpRealtime } from '@features/settings/mcp/mcpRealtimeController.ts';
import { McpRootsManager } from '@features/settings/mcp/mcpRoots.ts';
import { createMcpSaveCoordinator, type McpSaveCoordinator } from '@features/settings/mcp/mcpSaveCoordinatorController.ts';
import { McpSearchKeysManager } from '@features/settings/mcp/mcpSearchKeys.ts';
import { createMcpSectionExpansionState, type McpSectionExpansionState } from '@features/settings/mcp/mcpSectionExpansionState.ts';
import { McpServersManager } from '@features/settings/mcp/mcpServers.ts';
import { renderMcpConfigSubgroup } from '@features/settings/mcp/renderConfigSection.ts';
import { renderMcpConnectionsSubgroup } from '@features/settings/mcp/renderConnectionsSection.ts';
import { renderMcpCatalogSubgroup } from '@features/settings/mcp/renderResourcesToolsPromptsSections.ts';
import { renderMcpServersSubgroup } from '@features/settings/mcp/renderServersSection.ts';
import { renderMcpStatusSubgroup } from '@features/settings/mcp/renderStatusSection.ts';
import { applyMcpManagerData, collectMcpManagerFailures, countMcpManagerSuccesses, fetchMcpManagerData } from '@features/settings/mcp/service.ts';

type McpSectionMarkup = Record<'status' | 'tokens' | 'config' | 'servers' | 'connections' | 'interactions' | 'resources' | 'prompts' | 'tools' | 'search' | 'roots-form' | 'roots-list', string | null>;

interface McpPresentation extends McpDataBundle {
    tokens: string;
    rootIndex: number | null;
    locale: string;
}

const MCP_CONTAINER_ID = 'mcp-content';
class McpManager {
    readonly #host: McpManagerHost;
    readonly #servers: McpServersManager;
    readonly #connections: McpConnectionsManager;
    readonly #searchKeys: McpSearchKeysManager;
    readonly #roots: McpRootsManager;
    readonly #interactions: McpInteractionsManager;
    readonly #accessTokens: McpAccessTokensManager;
    readonly #saveCoordinator: McpSaveCoordinator;
    readonly #sectionExpansion: McpSectionExpansionState;
    readonly #lifecycle: SettingsSectionLifecycle = new SettingsSectionLifecycle();
    #availability: SettingsCapabilityAvailability = createSettingsCapabilityAvailability();
    #sectionActive = false;
    #activityRefreshesStarted = false;
    #hasLoaded = false;
    #rendered: McpPresentation | null = null;
    #realtimeRefreshPending = false;
    constructor({ host }: McpManagerDependencies) {
        if (!host) {
            throw new Error('McpManager requires a host instance');
        }
        this.#host = host;
        this.#sectionExpansion = createMcpSectionExpansionState();
        const rerender = (): void => {
            this.#renderIntoContainer();
        };
        const reload = this.reload;
        this.#servers = new McpServersManager({ host, reload });
        this.#connections = new McpConnectionsManager({ host, reload });
        this.#searchKeys = new McpSearchKeysManager({ host, reload });
        this.#roots = new McpRootsManager({ host, reload, rerender });
        this.#interactions = new McpInteractionsManager({ host, reload });
        this.#accessTokens = new McpAccessTokensManager({ host, reload });
        this.#saveCoordinator = createMcpSaveCoordinator({ servers: this.#servers, roots: this.#roots, searchKeys: this.#searchKeys, reload });
    }

    hasPendingChanges(): boolean {
        return this.#saveCoordinator.hasChanges();
    }

    arePendingChangesValid(): boolean {
        return this.#saveCoordinator.arePendingChangesValid();
    }

    savePendingChanges(): Promise<SaveUnitResult> {
        return this.#saveCoordinator.savePendingChanges();
    }
    async openCreateServerModal(): Promise<void> {
        await this.#servers.openCreateModal();
    }
    #snapshot(): McpPresentation {
        return {
            ...this.#host.data.getMcpData(),
            tokens: this.#accessTokens.renderSubgroup(this.#sectionExpansion.resolve),
            rootIndex: this.#host.editing.getMcpRootEditIndex(),
            locale: getCurrentLocale() + '|' + getResolvedLocalizationLocale()
        };
    }

    #sections(next: McpPresentation, previous: McpPresentation | null): McpSectionMarkup {
        const resolveExpanded = this.#sectionExpansion.resolve;
        const changed = (key: keyof McpPresentation): boolean => !previous || previous.locale !== next.locale || !deepEqual(previous[key], next[key], { nullishEqual: false });
        const serversChanged = changed('servers') || this.#host.view.pageDom.query('.mcp-server-enabled-toggle', this.#requireContainer()).some((toggle, index) => toggle.getAttribute('data-enabled') !== String(next.servers[index]?.enabled));
        return {
            status: changed('status') ? renderMcpStatusSubgroup(this.#host) : null,
            tokens: changed('tokens') ? next.tokens : null,
            config: !previous && this.#host.data.canPatchCoreConfig() ? renderMcpConfigSubgroup(this.#host, resolveExpanded) : null,
            servers: serversChanged ? renderMcpServersSubgroup(this.#host, resolveExpanded) : null,
            connections: changed('connections') ? renderMcpConnectionsSubgroup(this.#host, resolveExpanded) : null,
            interactions: changed('interactions') ? this.#interactions.renderSubgroup(resolveExpanded) : null,
            resources: changed('resources') ? renderMcpCatalogSubgroup(this.#host, 'resources', resolveExpanded) : null,
            prompts: changed('prompts') ? renderMcpCatalogSubgroup(this.#host, 'prompts', resolveExpanded) : null,
            tools: changed('tools') ? renderMcpCatalogSubgroup(this.#host, 'tools', resolveExpanded) : null,
            search: changed('searchKeys') || changed('searchProviders') ? this.#searchKeys.renderSubgroup(resolveExpanded) : null,
            'roots-form': changed('rootIndex') || (next.rootIndex !== null && changed('roots')) ? this.#roots.renderFormSection(resolveExpanded) : null,
            'roots-list': changed('roots') ? this.#roots.renderListSection(resolveExpanded) : null
        };
    }

    render(): TrustedHtml {
        this.#rendered = this.#snapshot();
        const sections = this.#sections(this.#rendered, null);
        return toTrustedUiHtml(`${renderSettingsCapabilityNotice(this.#availability)}<div class="settings-mcp-grid mcp-tools-scope">${Object.values(sections).join('')}</div>`);
    }
    setupEventListeners(): void {
        this.dispose();
        this.#lifecycle.mount();
        const container = this.#requireContainer();
        this.#syncControls(container, true);
        this.#host.execution.notifySaveChanged();
        bindMcpContainerHandlers({
            signal: this.#lifecycle.createAbortSignal('mcp-dispose'),
            host: this.#host,
            container,
            isAdmin: this.#host.services.isAdmin(),
            reload: async () => this.reload(),
            accessTokens: this.#accessTokens,
            servers: this.#servers,
            connections: this.#connections,
            searchKeys: this.#searchKeys,
            roots: this.#roots,
            interactions: this.#interactions,
            persistSectionExpansion: (sectionId, expanded) => this.#sectionExpansion.set(sectionId, expanded),
            requireDataValue: (element: Element, key: string) => this.#requireDataValue(element, key),
            requireNonNegativeIndex: (element: Element, key: string) => this.#requireNonNegativeIndex(element, key)
        });
        if (this.#host.services.isAdmin()) {
            this.#lifecycle.addCleanup(bindMcpRealtime(this.#host, async () => this.#handleRealtimeRefresh()));
        }
    }
    readonly reload = async (): Promise<boolean> => {
        const reloadRun = this.#lifecycle.beginReload('mcp-reload');
        if (reloadRun === null) {
            return false;
        }
        try {
            const accessTokensResult = settleSettingsCapability(() => this.#accessTokens.reload(reloadRun.signal));
            let successfulCapabilities = 0;
            const failures: Error[] = [];
            if (this.#host.services.isAdmin()) {
                const [tokens, data] = await Promise.all([accessTokensResult, fetchMcpManagerData(this.#host, reloadRun.signal)]);
                if (!this.#lifecycle.isReloadCurrent(reloadRun)) {
                    return false;
                }
                applyMcpManagerData(this.#host, data);
                successfulCapabilities = countMcpManagerSuccesses(data) + (tokens.succeeded ? 1 : 0);
                failures.push(...collectMcpManagerFailures(data));
                if (!tokens.succeeded && tokens.error) failures.push(tokens.error);
            } else {
                const tokens = await accessTokensResult;
                successfulCapabilities = tokens.succeeded ? 1 : 0;
                if (!tokens.succeeded && tokens.error) failures.push(tokens.error);
            }
            if (!this.#lifecycle.isReloadCurrent(reloadRun)) {
                return false;
            }
            const expectedCapabilities = this.#host.services.isAdmin() ? 10 : 1;
            this.#availability = failures.length === 0 ? markSettingsCapabilityReady() : markSettingsCapabilityFailed(this.#availability, successfulCapabilities > 0);
            this.#hasLoaded = true;
            for (const failure of failures) {
                this.#host.execution.feedback.handle(failure, 'MCP manager capability reload', { severity: 'warn' });
            }
            this.#renderIntoContainer();
            if (successfulCapabilities !== expectedCapabilities) {
                this.#host.execution.feedback.show(i18n.t('settings.mcp.errors.reloadFailed'), 'error');
                return false;
            }
            return true;
        } catch (error) {
            if (!this.#lifecycle.isReloadCurrent(reloadRun)) {
                return false;
            }
            const runtimeError = ensureError(error);
            errorHandler.warn('McpManager', 'MCP manager reload failed', runtimeError);
            this.#host.execution.feedback.show(i18n.t('settings.mcp.errors.reloadFailed'), 'error');
            return false;
        } finally {
            if (this.#lifecycle.isCurrent(reloadRun)) {
                this.#lifecycle.completeReload(reloadRun);
                this.#schedulePendingRealtimeRefresh();
            }
        }
    };

    setSectionActive(active: boolean): void {
        if (this.#sectionActive === active) {
            return;
        }
        this.#sectionActive = active;
        if (!active) {
            if (this.#lifecycle.hasActiveReload) this.#hasLoaded = false;
            this.#lifecycle.abortReload('mcp-section-hidden');
            return;
        }
        if (!this.#activityRefreshesStarted) {
            return;
        }
        if (!this.#hasLoaded || this.#realtimeRefreshPending) {
            this.#realtimeRefreshPending = false;
            terminateHandledPromise(this.reload());
        }
    }

    async startActivityRefreshes(): Promise<boolean> {
        this.#activityRefreshesStarted = true;
        if (!this.#sectionActive || this.#hasLoaded) {
            return true;
        }
        return await this.reload();
    }

    dispose(): void {
        this.#lifecycle.dispose('mcp-dispose');
    }
    #renderIntoContainer(): void {
        if (!this.#lifecycle.isMounted) {
            return;
        }
        const container = this.#requireContainer();
        const hadPendingChanges = this.hasPendingChanges();
        const grid = this.#host.view.pageDom.requireHTMLElement('.settings-mcp-grid', container);
        const next = this.#snapshot();
        const sections = this.#sections(next, this.#rendered);
        const changes = Object.entries(sections).flatMap(([name, markup]) => {
            if (markup === null) return [];
            const section = this.#host.view.pageDom.requireHTMLElement(`.settings-section--mcp-${name}`, grid);
            return [{ section, replacement: dom.createFragment(toTrustedUiHtml(markup)) }];
        });
        const notice = dom.createFragment(toTrustedUiHtml(renderSettingsCapabilityNotice(this.#availability)));
        const previous = this.#host.view.pageDom.optional('.settings-capability-notice', container);
        if (previous) previous.replaceWith(notice);
        else grid.before(notice);
        for (const { section, replacement } of changes) section.replaceWith(replacement);
        this.#rendered = next;
        this.#syncControls(container, sections.search !== null);
        if (hadPendingChanges || this.hasPendingChanges()) this.#host.execution.notifySaveChanged();
        this.#host.services.filterSettings();
    }
    #syncControls(container: HTMLElement, searchReplaced: boolean): void {
        requireButtonElement(this.#host.view.pageDom, UI_IDS.MCP_ACCESS_TOKEN_CREATE, 'MCP control', container);

        if (this.#host.services.isAdmin()) {
            requireButtonElement(this.#host.view.pageDom, UI_IDS.MCP_REFRESH, 'MCP control', container);
            requireButtonElement(this.#host.view.pageDom, UI_IDS.MCP_SERVER_ADD, 'MCP control', container);
            requireButtonElement(this.#host.view.pageDom, UI_IDS.MCP_ROOT_CANCEL, 'MCP control', container);

            const searchProviderSelect = requireSelectElement(this.#host.view.pageDom, UI_IDS.MCP_SEARCH_PROVIDER_SELECT, 'MCP control', container);
            if (searchReplaced) {
                this.#searchKeys.syncSearchProviderFields(searchProviderSelect);
                syncMcpFormDefaultsToCurrent(this.#host.view.pageDom.requireHTMLElement('.settings-section--mcp-search', container));
                this.#searchKeys.syncPendingFieldStates();
            }
            this.#roots.syncPendingFieldStates();
        }
    }
    async #handleRealtimeRefresh(): Promise<boolean> {
        if (!this.#sectionActive || this.#lifecycle.hasActiveReload) {
            this.#realtimeRefreshPending = true;
            return false;
        }
        return await this.reload();
    }
    #schedulePendingRealtimeRefresh(): void {
        if (!this.#sectionActive || !this.#realtimeRefreshPending) {
            return;
        }
        this.#realtimeRefreshPending = false;
        terminateHandledPromise(this.reload());
    }
    #requireContainer(): HTMLElement {
        return this.#host.view.pageDom.requireHTMLElement(MCP_CONTAINER_ID);
    }
    #requireDataValue(element: Element, key: string): string {
        return requireTrimmedDataAttribute(element, key, 'MCP action element');
    }
    #requireNonNegativeIndex(element: Element, key: string): number {
        return requireNonNegativeIntegerDataAttribute(element, key, 'MCP action element');
    }
}
export { McpManager };
