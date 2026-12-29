/* SoAI - Model detail parameter and test-modal runtime composition [frontend/assets/ts/pages/modeldetail/controllers/page/modelDetailRuntimeComposition.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { errorHandler } from '@core/errorHandler.ts';
import { ensureError } from '@core/errors/coerce.ts';
import type { PageControlsStorageInput } from '@core/pagecontrols/storageController.ts';
import type { PageLifecycle } from '@core/routing/pages/basepage/PageLifecycle.ts';
import type { PageDom } from '@core/routing/pages/basepagecore/PageDom.ts';
import type { PageFeedback } from '@core/routing/pages/basepagecore/PageFeedback.ts';
import type { PageResources } from '@core/routing/pages/basepagecore/PageResources.ts';
import type { PageServices } from '@core/routing/pages/basepagecore/PageServices.ts';
import type { PageUi } from '@core/routing/pages/basepagecore/PageUi.ts';
import type { PageCollapsibleCards } from '@core/routing/pages/basepagelayout/PageCollapsibleCards.ts';
import type { PageStreaming } from '@core/routing/pages/basepagestreams/PageStreaming.ts';
import type { TrustedHtml } from '@core/security/public.ts';
import { isBoolean, isNumber, isObject } from '@core/typeGuards.ts';
import type { JsonObject } from '@core/types/jsonValues.ts';
import { i18n } from '@core/i18n/index.ts';
import { isModelRuntimeLoaded } from '@core/models/modelStatus.ts';
import { copyTextWithHostClipboardFeedback } from '@core/ui/notifications/clipboardCopy.ts';
import type { NotificationType } from '@core/ui/notifications/notifications.ts';
import { TestModalManager, type TestModalManagerHost } from '@features/modeldetail/public.ts';
import type { ModalPresenterApi } from '@core/modals/modalPresenter.ts';
import type { PageLayout } from '@core/routing/pages/basepagelayout/PageLayout.ts';
import type { StatusManager } from '@core/state/public.ts';
import type { ModelDetailSession } from '@pages/modeldetail/state/ModelDetailSession.ts';
import type { ChangeNotificationSource } from '@core/primitives/changeNotificationSource.ts';
import { isCollapseController, isTestModalLogStreamHandle } from '@pages/modeldetail/contracts/modelDetailPageSupport.ts';
import { ParameterStateManager } from '@pages/modeldetail/controllers/ParameterStateManager.ts';
import { ParameterViewManager } from '@pages/modeldetail/controllers/ParameterViewManager.ts';
import type { ParameterViewHost } from '@pages/modeldetail/controllers/parameterviewmanager/types.ts';
import { canStopModelDetailPlugin, getModelDetailDisplayName, getModelDetailPluginStatus } from '@pages/modeldetail/controllers/page/state.ts';
import { toModelDetailIconOptions } from '@pages/modeldetail/rendering/modelDetailIconOptions.ts';

interface ModelDetailRuntimeOwners {
    pageDom: PageDom;
    pageResources: PageResources;
    pageElements: PageUi;
    pageLifecycle: PageLifecycle;
    collapsibleCards: PageCollapsibleCards;
    streaming: PageStreaming;
    services: PageServices;
    feedback: PageFeedback;
    storage: PageControlsStorageInput;
    dom: {
        getDocument(): Document;
        getData(element: Element | null, key: string): string | null | undefined;
        resolveAll(selector: string, context?: import('@core/dom/types.ts').DOMQueryRoot): Element[];
        replaceElement(target: Element, newContent: Node | TrustedHtml, context?: Element | null): Element | null;
    };
    layout: PageLayout;
    modalPresenter: ModalPresenterApi;
    saveRequests: ChangeNotificationSource;
    session: ModelDetailSession;
    statusManager: StatusManager;
}

interface ModelDetailRuntimeComposition {
    streamManager: ReturnType<PageStreaming['runtime']>;
    parameterState: ParameterStateManager;
    parameterView: ParameterViewManager;
    testModalManager: TestModalManager;
    copyText: (value: string) => Promise<void>;
}

const composeModelDetailRuntime = (owners: ModelDetailRuntimeOwners): ModelDetailRuntimeComposition => {
    const streamManager = owners.streaming.runtime();
    const parameterState = new ParameterStateManager(() => owners.services.mountScope.admission.canMutate());
    const parameterView = new ParameterViewManager({ host: createParameterViewDependencies(owners), parameterState });
    const testModalManager = new TestModalManager({ host: createTestModalDependencies(owners, streamManager) });
    return { streamManager, parameterState, parameterView, testModalManager, copyText: (value) => copyModelDetailText(owners, value) };
};

const createParameterViewDependencies = (owners: ModelDetailRuntimeOwners): ParameterViewHost => ({
    pageDom: owners.pageDom,
    pageResources: owners.pageResources,
    $: (selector, context) => owners.pageDom.optional(selector, context),
    $$: (selector, context) => owners.pageDom.query(selector, context),
    storage: owners.storage,
    setUIValue: (element, value, options) => owners.pageElements.setValue(element, value, options),
    getIconSync: (name, options) => owners.services.getIconFromStringSync(name, options),
    dom: owners.dom,
    notifySaveChanged: () => owners.saveRequests.notify(),
    updateUnsavedParametersBadge: (count) => owners.layout.getTabs()?.updateTabNotifyBadge('parameters', count, i18n.plural('modelDetail.parameters.unsavedCount', count, { count: i18n.formatNumber(count) }))
});

const createTestModalDependencies = (owners: ModelDetailRuntimeOwners, streamManager: ReturnType<PageStreaming['runtime']>): TestModalManagerHost => {
    const status = owners.statusManager;
    const mutate = (element: Element | null, operation: (target: Element) => void): void => {
        if (element) operation(element);
    };
    return {
        owner: owners.services.mountScope,
        model: {
            getDocument: () => owners.dom.getDocument(),
            getModel: () => owners.session.model,
            modalPresenter: owners.modalPresenter,
            streamLogs: (source, handlers, options) => {
                const handle = streamManager.connection.streamLogs(source, handlers, options ?? {});
                if (!isTestModalLogStreamHandle(handle)) throw new Error('ModelDetailPage requires streamLogs handle with close()');
                return handle;
            },
            getPluginStatus: () => getModelDetailPluginStatus(owners.session.model, owners.session.pluginSnapshot),
            isModelLoaded: () => owners.session.model !== null && isModelRuntimeLoaded(status, owners.session.model),
            canStopPlugin: () => canStopModelDetailPlugin(owners.session.model, owners.session.pluginSnapshot),
            getModelDisplayName: () => getModelDetailDisplayName(owners.session.model)
        },
        view: {
            optionalUI: (selector, context) => owners.pageDom.optional(selector, context),
            showNotification: (message, type) => owners.feedback.show(message, type),
            sanitizeText: (value) => owners.services.sanitizeText(value === null || value === undefined ? value : String(value)),
            hasClipboardSupport: () => owners.services.hasClipboardSupport(),
            copyToClipboard: (value, options) => copyModelDetailText(owners, value, options),
            setTimer: (functionValue, delay, options) => requireTimer(owners.pageResources.setTimer(functionValue, delay, normalizeTimerOptions(options))),
            clearTimer: (timerId) => {
                if (isNumber(timerId)) owners.pageResources.clearTimer(timerId);
            },
            toggleClassName: (element, className, force) => mutate(element, (target) => owners.pageDom.toggleClass(target, className, force)),
            addClassName: (element, className) => mutate(element, (target) => owners.pageDom.addClass(target, className)),
            removeClassName: (element, className) => mutate(element, (target) => owners.pageDom.removeClass(target, className)),
            updateText: (element, text) => mutate(element, (target) => owners.pageDom.updateText(target, text)),
            updateHTML: (element, html, options) => mutate(element, (target) => owners.pageDom.updateHtml(target, html, options)),
            updateProperty: (element, property, value) => mutate(element, (target) => owners.pageDom.updateProperty(target, property, value))
        },
        workflow: {
            statusManager: {
                getColor: (value) => status.getColor(value),
                getDescription: (value) => status.getDescription(value),
                isError: (value) => status.isError(value)
            },
            runWithBoundary: (name, functionValue) => owners.pageLifecycle.run(name, functionValue),
            createLogsCollapseController: (options) => {
                const controller = owners.collapsibleCards.configure(options);
                if (!isCollapseController(controller)) throw new Error('ModelDetailPage configureCardCollapse must return a collapse controller');
                return controller;
            },
            getIconSync: (name, options) => owners.services.getIconFromStringSync(name, toModelDetailIconOptions(options))
        }
    };
};

const normalizeTimerOptions = (options?: JsonObject): { repeat?: boolean; immediate?: boolean } => {
    if (!isObject(options)) return {};
    const normalized: { repeat?: boolean; immediate?: boolean } = {};
    if (isBoolean(options['repeat'])) normalized.repeat = options['repeat'];
    if (isBoolean(options['immediate'])) normalized.immediate = options['immediate'];
    return normalized;
};

const requireTimer = (timerId: number | null): number => {
    if (timerId === null) throw new Error('ModelDetail test modal timer was not scheduled');
    return timerId;
};

const copyModelDetailText = async (owners: ModelDetailRuntimeOwners, value: string, options?: { notify?: (message: string, type: NotificationType) => void }): Promise<void> => {
    try {
        await copyTextWithHostClipboardFeedback(
            {
                copyToClipboard: (text, copyOptions) => owners.services.copyToClipboard(text, copyOptions),
                hasClipboardSupport: () => owners.services.hasClipboardSupport(),
                showNotification: (message, type) => {
                    if (options?.notify) {
                        options.notify(message, type);
                        return;
                    }
                    owners.feedback.show(message, type);
                }
            },
            { text: value, successMessage: i18n.t('common.clipboard.copied'), unavailableMessage: i18n.t('common.clipboard.copyUnavailable'), unavailableType: 'error' }
        );
    } catch (error) {
        errorHandler.error('ModelDetailPage', 'copyToClipboard failed', ensureError(error));
    }
};

export { composeModelDetailRuntime };
export type { ModelDetailRuntimeComposition, ModelDetailRuntimeOwners };
