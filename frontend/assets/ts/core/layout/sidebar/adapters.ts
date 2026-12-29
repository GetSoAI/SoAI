/* SoAI - Shared frontend layout sidebar adapters [frontend/assets/ts/core/layout/sidebar/adapters.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { getAdminOnlySidebarPages, getSidebarBlocklist, getSidebarComponentTargets, getSidebarNavigationBlueprint } from '@core/routeregistry/service.ts';
import { MAIN_STATE_SERVICE_ID } from '@core/indicators/protocols.ts';
import { SidebarBusyIndicatorRegistry, type SidebarBusyPageId } from '@core/layout/sidebar/busyIndicatorRegistry.ts';
import { requireStringRecord, requireStringSet } from '@core/layout/sidebar/foundation.ts';
import { SidebarLinkIndicatorController } from '@core/layout/sidebar/linkIndicator.ts';
import { SidebarPluginIndicatorController, type SidebarStoragePluginIndicatorContract } from '@core/layout/sidebar/pluginIndicator.ts';
import { SidebarVersionController, type SidebarVersionDomRefKey } from '@core/layout/sidebar/version.ts';
import { requireSidebarConfigEntries, type SidebarConfigEntry } from '@core/layout/sidebar/view.ts';

interface SidebarStaticConfig {
    routeComponentMap: Record<string, string>;
    routeBlocklist: Set<string>;
    adminOnlyItems: Set<string>;
    defaultSidebarConfig: ReadonlyArray<SidebarConfigEntry>;
}

interface SidebarAuxControllerFactory {
    canManagePlugins(): boolean;
    getPageLink: (pageId: string) => HTMLElement | null;
    resolveStorage: () => Promise<SidebarStoragePluginIndicatorContract | null>;
    isCollapsed: () => boolean;
    getDomRef: (key: SidebarVersionDomRefKey) => HTMLElement | null;
}

interface SidebarAuxControllers {
    pluginIndicator: SidebarPluginIndicatorController;
    chatIndicator: SidebarLinkIndicatorController;
    busyIndicatorRegistry: SidebarBusyIndicatorRegistry;
    automationRunningIndicator: SidebarLinkIndicatorController;
    versionController: SidebarVersionController;
}

const createSidebarStaticConfig = (): SidebarStaticConfig => {
    const routeComponentMap = requireStringRecord(getSidebarComponentTargets(), 'Sidebar component targets');
    const routeBlocklist = requireStringSet(getSidebarBlocklist(), 'Sidebar blocklist');
    const adminOnlyItems = new Set(getAdminOnlySidebarPages());

    const sidebarBlueprint = requireSidebarConfigEntries(getSidebarNavigationBlueprint(), 'Sidebar navigation blueprint');
    const defaultSidebarConfigEntries: SidebarConfigEntry[] = [{ type: 'separator' }, ...sidebarBlueprint, { type: 'separator' }, { type: 'component', id: 'main-state', component: MAIN_STATE_SERVICE_ID, section: 'status' }];
    const defaultSidebarConfig: ReadonlyArray<SidebarConfigEntry> = Object.freeze(defaultSidebarConfigEntries);

    return {
        routeComponentMap,
        routeBlocklist,
        adminOnlyItems,
        defaultSidebarConfig
    };
};

const createSidebarAuxControllers = (factory: SidebarAuxControllerFactory): SidebarAuxControllers => {
    const createLinkIndicator = (pageId: string, indicatorClassName: string): SidebarLinkIndicatorController => new SidebarLinkIndicatorController({ host: { getLink: () => factory.getPageLink(pageId) }, indicatorClassName });
    const pluginIndicator = new SidebarPluginIndicatorController({
        canManagePlugins: factory.canManagePlugins,
        getPluginsLink: () => factory.getPageLink('plugins'),
        resolveStorage: () => factory.resolveStorage()
    });
    const chatIndicator = createLinkIndicator('chat', 'sidebar-chat-indicator');
    const busyPages: readonly SidebarBusyPageId[] = ['chat', 'plugins', 'models', 'fileExplorer'];
    const busyIndicatorRegistry = new SidebarBusyIndicatorRegistry(busyPages.map((pageId) => ({ pageId, controller: createLinkIndicator(pageId, 'sidebar-busy-indicator') })));
    const automationRunningIndicator = createLinkIndicator('automation', 'sidebar-busy-indicator');
    const versionController = new SidebarVersionController({
        isCollapsed: () => factory.isCollapsed(),
        getDomRef: (key) => factory.getDomRef(key)
    });
    return { pluginIndicator, chatIndicator, busyIndicatorRegistry, automationRunningIndicator, versionController };
};

export { createSidebarAuxControllers, createSidebarStaticConfig };
export type { SidebarAuxControllers };
