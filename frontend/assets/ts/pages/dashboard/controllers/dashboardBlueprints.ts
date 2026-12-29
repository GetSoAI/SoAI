/* SoAI - Dashboard page blueprints [frontend/assets/ts/pages/dashboard/controllers/dashboardBlueprints.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import type { TrustedHtml } from '@core/security/public.ts';
import { i18n } from '@core/i18n/index.ts';
import type { RequestDistributionSource } from '@core/models/requestDistribution.ts';
import { resolveRequestDistributionSourceToggleLabel } from '@core/models/requestDistributionRendering.ts';
import { uiHtml } from '@core/security/uiHtml.ts';
import { renderSectionButton } from '@core/ui/sectionButton.ts';
import { DASHBOARD_ACTION_LOGS_SIZE_DECREASE, DASHBOARD_ACTION_LOGS_SIZE_INCREASE, DASHBOARD_ACTION_RECENT_CHATS_NEW, DASHBOARD_ACTION_REQUEST_DISTRIBUTION_SOURCE_TOGGLE, DASHBOARD_REQUEST_DISTRIBUTION_SOURCE_TOGGLE_ID } from '@pages/dashboard/actions.ts';

type DashboardBlueprintId = 'status' | 'logs' | 'plugins' | 'models' | 'hardwareWidgets' | 'network' | 'storage' | 'imagecard' | 'memo' | 'requests' | 'productCapabilities' | 'clock' | 'throughput' | 'quickActions' | 'recentChats';

const isDashboardBlueprintId = (value: string): value is DashboardBlueprintId => {
    switch (value) {
        case 'status':
        case 'logs':
        case 'plugins':
        case 'models':
        case 'hardwareWidgets':
        case 'network':
        case 'storage':
        case 'imagecard':
        case 'memo':
        case 'requests':
        case 'productCapabilities':
        case 'clock':
        case 'throughput':
        case 'quickActions':
        case 'recentChats':
            return true;
        default:
            return false;
    }
};

interface DashboardBlueprintRendererSet {
    renderStatusSection: () => void;
    renderProductCapabilitiesSection: () => void;
    renderPluginsSection: () => void;
    renderModelsSection: () => void;
    renderHardwareWidgetsSection: () => Promise<void>;
    renderNetworkInterfacesSection: () => void;
    renderStorageSection: () => void;
    renderImageCardSection: () => void;
    renderMemoSection: () => void;
    renderClockSection: () => void;
    renderThroughputSection: () => void;
    renderQuickActionsSection: () => void;
    renderRecentChatsSection: () => void;
    renderRequestsSection: () => void;
    renderLogs: () => void;
    getRequestDistributionSource: () => RequestDistributionSource;
    getRequestDistributionNextSource: () => RequestDistributionSource;
    buildImageCardControls: () => TrustedHtml;
    buildMemoControls: () => TrustedHtml;
    buildThroughputControls: () => TrustedHtml;
}

interface DashboardBlueprintsDependencies {
    renderers: DashboardBlueprintRendererSet;
    includeProductCapabilities: boolean;
}

interface DashboardBlueprint {
    layout: { x: number; y: number; width: number; height: number };
    render: () => void | Promise<void>;
    showSubtitle: boolean;
    controls?: () => TrustedHtml;
}

const createDashboardBlueprints = (dependencies: DashboardBlueprintsDependencies): Map<DashboardBlueprintId, DashboardBlueprint> => {
    const blueprints: Map<DashboardBlueprintId, DashboardBlueprint> = new Map([
        [
            'status',
            {
                layout: { x: 0, y: 0, width: 1, height: 1 },
                render: () => dependencies.renderers.renderStatusSection(),
                showSubtitle: false
            }
        ],
        [
            'logs',
            {
                layout: { x: 1, y: 0, width: 4, height: 1 },
                render: () => dependencies.renderers.renderLogs(),
                showSubtitle: false,
                controls: () => {
                    const sizeDecreaseLabel = i18n.t('dashboard.sections.logs.sizeDecrease');
                    const sizeIncreaseLabel = i18n.t('dashboard.sections.logs.sizeIncrease');
                    const sizeDecrease = renderSectionButton({ id: 'logs-size-decrease', action: DASHBOARD_ACTION_LOGS_SIZE_DECREASE, label: sizeDecreaseLabel, icon: 'minus' });
                    const sizeIncrease = renderSectionButton({ id: 'logs-size-increase', action: DASHBOARD_ACTION_LOGS_SIZE_INCREASE, label: sizeIncreaseLabel, icon: 'add', variant: 'ui-round-button--dark' });
                    return uiHtml`${sizeDecrease}${sizeIncrease}`;
                }
            }
        ],
        [
            'plugins',
            {
                layout: { x: 0, y: 1, width: 1, height: 1 },
                render: () => dependencies.renderers.renderPluginsSection(),
                showSubtitle: false
            }
        ],
        [
            'models',
            {
                layout: { x: 1, y: 1, width: 1, height: 1 },
                render: () => dependencies.renderers.renderModelsSection(),
                showSubtitle: false
            }
        ],
        [
            'hardwareWidgets',
            {
                layout: { x: 2, y: 1, width: 3, height: 1 },
                render: () => dependencies.renderers.renderHardwareWidgetsSection(),
                showSubtitle: false
            }
        ],
        [
            'network',
            {
                layout: { x: 1, y: 2, width: 2, height: 1 },
                render: () => dependencies.renderers.renderNetworkInterfacesSection(),
                showSubtitle: false,
                controls: () => uiHtml`<span class="u-text-tertiary" id="dashboardNetworkSummary">${i18n.t('hardware.common.detecting')}</span>`
            }
        ],
        [
            'storage',
            {
                layout: { x: 3, y: 2, width: 2, height: 1 },
                render: () => dependencies.renderers.renderStorageSection(),
                showSubtitle: false,
                controls: () => uiHtml`<span class="u-text-tertiary" id="dashboardStorageSummary">${i18n.t('hardware.common.detecting')}</span>`
            }
        ],
        [
            'imagecard',
            {
                layout: { x: 0, y: 3, width: 1, height: 1 },
                render: () => dependencies.renderers.renderImageCardSection(),
                showSubtitle: false,
                controls: () => dependencies.renderers.buildImageCardControls()
            }
        ],
        [
            'memo',
            {
                layout: { x: 1, y: 3, width: 1, height: 1 },
                render: () => dependencies.renderers.renderMemoSection(),
                showSubtitle: false,
                controls: () => dependencies.renderers.buildMemoControls()
            }
        ],
        [
            'requests',
            {
                layout: { x: 0, y: 2, width: 1, height: 1 },
                render: () => dependencies.renderers.renderRequestsSection(),
                showSubtitle: false,
                controls: () => {
                    const source = dependencies.renderers.getRequestDistributionSource();
                    const label = resolveRequestDistributionSourceToggleLabel(dependencies.renderers.getRequestDistributionNextSource());
                    return renderSectionButton({ id: DASHBOARD_REQUEST_DISTRIBUTION_SOURCE_TOGGLE_ID, action: DASHBOARD_ACTION_REQUEST_DISTRIBUTION_SOURCE_TOGGLE, label, icon: 'request-distribution-source', pressed: source !== 'model' });
                }
            }
        ],
        [
            'clock',
            {
                layout: { x: 0, y: 4, width: 1, height: 1 },
                render: () => dependencies.renderers.renderClockSection(),
                showSubtitle: false
            }
        ],
        [
            'throughput',
            {
                layout: { x: 0, y: 4, width: 1, height: 1 },
                render: () => dependencies.renderers.renderThroughputSection(),
                showSubtitle: false,
                controls: () => dependencies.renderers.buildThroughputControls()
            }
        ],
        [
            'quickActions',
            {
                layout: { x: 1, y: 4, width: 1, height: 1 },
                render: () => dependencies.renderers.renderQuickActionsSection(),
                showSubtitle: false
            }
        ],
        [
            'recentChats',
            {
                layout: { x: 0, y: 5, width: 1, height: 1 },
                render: () => dependencies.renderers.renderRecentChatsSection(),
                showSubtitle: false,
                controls: () => renderSectionButton({ id: 'dashboard-recent-chats-new', action: DASHBOARD_ACTION_RECENT_CHATS_NEW, label: i18n.t('chat.sidebar.newChat'), icon: 'add', variant: 'ui-round-button--success' })
            }
        ]
    ]);

    if (dependencies.includeProductCapabilities) {
        blueprints.set('productCapabilities', {
            layout: { x: 2, y: 3, width: 2, height: 1 },
            render: () => dependencies.renderers.renderProductCapabilitiesSection(),
            showSubtitle: false
        });
    }

    return blueprints;
};

export { createDashboardBlueprints };
export { isDashboardBlueprintId };
export type { DashboardBlueprint, DashboardBlueprintId };
