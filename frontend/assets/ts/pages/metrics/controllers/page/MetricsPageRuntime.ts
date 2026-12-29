/* SoAI - Metrics page aggregate runtime ownership [frontend/assets/ts/pages/metrics/controllers/page/MetricsPageRuntime.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import type { PageHost } from '@core/routing/pages/basepagecore/PageHost.ts';
import type { StorageService } from '@core/storage/StorageService.ts';
import { toJsonCompatibleValue } from '@core/primitives/clone.ts';
import { ExportPreviewModal } from '@features/exportpreview/public.ts';
import type { MetricsAdvancedModalHost } from '@features/metrics/public.ts';
import { metricsLogger } from '@pages/metrics/contracts/MetricsPageSupport.ts';
import { trimMetricsCandlestickData } from '@pages/metrics/controllers/page/adapters.ts';
import { normalizeMetricsIntValue } from '@pages/metrics/controllers/page/constants.ts';
import type { MetricsRuntimeContext, MetricsRuntimeOperations, MetricsRuntimeOwners, MetricsRuntimeServices } from '@pages/metrics/controllers/page/contracts.ts';
import { syncMetricsChartControls } from '@pages/metrics/controllers/page/effects.ts';
import { createRoutedMovablePanelHost, createStoredMovablePanelLayout, MovablePanelLayoutController } from '@core/routing/pages/movablesections/panelLayoutController.ts';
import { createMetricsMovableLayoutConfig } from '@pages/metrics/rendering/layout/service.ts';
import type { MetricsPanelBlueprint, MetricsPanelId } from '@pages/metrics/rendering/layout/types.ts';
import { MetricsPageSession } from '@pages/metrics/controllers/page/MetricsPageSession.ts';
import { MetricsHistoryController } from '@pages/metrics/controllers/page/metricsHistoryController.ts';
import { MetricsRevealController } from '@pages/metrics/controllers/page/metricsRevealController.ts';
import { resolveMetricsHistoryPointBudget } from '@pages/metrics/controllers/page/state.ts';
import { getMetricsCachedUiElement, resolveMetricsTableBodyContext } from '@pages/metrics/controllers/page/tables.ts';
import { createMetricsPageServices, MetricsDeferredController } from '@pages/metrics/services/runtime.ts';

class MetricsPageRuntime implements MetricsRuntimeContext {
    readonly state: MetricsPageSession;
    readonly owners: MetricsRuntimeOwners;
    readonly metricsServices: MetricsRuntimeServices;
    readonly operations: MetricsRuntimeOperations;
    readonly history: MetricsHistoryController;
    readonly presentation: MetricsRevealController;
    readonly deferredController: MetricsDeferredController;
    readonly layoutController: MovablePanelLayoutController<MetricsPanelId, MetricsPanelBlueprint>;
    readonly advancedModalHost: MetricsAdvancedModalHost;

    constructor(owners: MetricsRuntimeOwners & { storage: StorageService; pageHost: PageHost }) {
        this.owners = owners;
        this.state = new MetricsPageSession(owners.storage);
        this.presentation = new MetricsRevealController();
        const pageServices = createMetricsPageServices({ owners: { pageContext: owners.pageContext, pageElements: owners.pageElements }, requestPresentation: () => this.presentation.requestRefresh() });
        const exportPreviewModal = new ExportPreviewModal({
            host: {
                owner: owners.services.mountScope,
                modals: owners.services.modals,
                requireHTMLElement: (selector, context) => owners.pageDom.requireHTMLElement(selector, context),
                runWithBoundary: (boundaryKey, task) => owners.pageLifecycle.run(boundaryKey, task),
                addClassName: (target, className) => owners.pageDom.addClass(target, className),
                removeClassName: (target, className) => owners.pageDom.removeClass(target, className),
                updateText: (target, text) => owners.pageDom.updateText(target, text),
                showNotification: (message, type) => owners.feedback.show(message, type)
            }
        });
        this.metricsServices = { ...pageServices, exportPreviewModal };
        this.operations = {
            logger: (level, message, error) => metricsLogger(level, message, error),
            normalizeMetricsInt: (value, min = 1) => normalizeMetricsIntValue(value, min),
            getCachedUI: (id) => getMetricsCachedUiElement(this, id),
            resolveTableBodyContext: (tableId) => resolveMetricsTableBodyContext(this, tableId),
            getDomContext: () => owners.pageHost.getContext(),
            pointBudget: () => resolveMetricsHistoryPointBudget(this),
            requestAnimationFrame: (callback) => owners.pageResources.tracker.requestAnimationFrame(callback),
            cancelAnimationFrame: (frameId) => owners.pageResources.tracker.cancelAnimationFrame(frameId),
            syncChartControls: (options = {}) => syncMetricsChartControls(this, options),
            trimCandlestickData: (force = false) => trimMetricsCandlestickData(this, force)
        };
        this.history = new MetricsHistoryController(this);
        this.deferredController = new MetricsDeferredController(this);
        this.layoutController = new MovablePanelLayoutController<MetricsPanelId, MetricsPanelBlueprint>({
            owner: owners.services.mountScope,
            host: createRoutedMovablePanelHost(owners, metricsLogger),
            storage: createStoredMovablePanelLayout(this.state.storage, 'metrics_layout'),
            config: createMetricsMovableLayoutConfig(),
            contextId: 'metrics.layout',
            isCustomizationDisabled: () => this.state.storage.getDashboardLocked()
        });
        this.advancedModalHost = {
            getMetricsSnapshot: () => toJsonCompatibleValue(this.state.currentMetrics ?? null),
            getTelemetryStatusSnapshot: () => toJsonCompatibleValue(this.metricsServices.telemetry?.getStatus?.() ?? null)
        };
    }
}

export { MetricsPageRuntime };
