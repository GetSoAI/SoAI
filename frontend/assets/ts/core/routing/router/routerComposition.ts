/* SoAI - Shared routing router composition [frontend/assets/ts/core/routing/router/routerComposition.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { setModalOpenState } from '@core/modals/render.ts';
import { MODAL_ROOT_CLASS } from '@core/modals/guards.ts';
import { terminateHandledPromise } from '@core/primitives/terminateHandledPromise.ts';
import { createNavigationMiddlewareController } from '@core/navigationMiddleware.ts';
import { PageContext } from '@core/pagecontext/public.ts';
import { resolveErrorState } from '@core/pageoutlet/actions.ts';
import { createReloadHandler, type RouterLifecycleDependencies } from '@core/routing/router/pageOutlet.ts';
import { getRouteFromHash } from '@core/routing/router/actions.ts';
import { registerCoreNavigationMiddleware, useRouterNavigationMiddleware } from '@core/routing/router/guards.ts';
import type { RouterDependencies } from '@core/routing/router/routerDependencies.ts';
import type { RouterHost } from '@core/routing/router/routerHost.ts';
import { getLocation, getWindow } from '@core/environment/public.ts';
import { RouterBrowserNavigation } from '@core/routing/router/events.ts';
import { telemetry } from '@core/telemetry/service.ts';
import type { JsonValue } from '@core/types/jsonValues.ts';
import { RouterLocalizationRefreshController, type RouterLocalizationHost } from '@core/routing/router/localizationRefresh.ts';
import { ensureError } from '@core/errors/coerce.ts';

const emitRouterEvent = (stage: string, data: Record<string, JsonValue | null | undefined> = {}, severity: string = 'info'): void => {
    telemetry.emit({ module: 'Router', stage, severity, message: stage, data });
};

const createPaneResources = (dependencies: RouterDependencies, pageContext: PageContext, host: Omit<RouterLocalizationHost, 'hasOpenModals'>) => {
    const { PageOutlet, pageRegistry, errorHandler } = dependencies;
    const refreshFocusedProjection = (): void => {
        try {
            dependencies.pagePanes.refreshFocusedProjection();
        } catch (error) {
            errorHandler.warn('Router', 'Focused outlet projection failed', ensureError(error));
        }
    };
    const pageOutlet = new PageOutlet({
        onStateChanged: refreshFocusedProjection,
        emitEvent: emitRouterEvent,
        onPreservedPageFailure: (error) => {
            const state = resolveErrorState(error);
            pageContext.notifications.error(state.detail ?? state.label);
        },
        onRetry: () => {
            const route = host.getCurrentRoute();
            if (route) terminateHandledPromise(host.navigate(route));
        },
        pageRegistry,
        spinnerWorkerUrl: dependencies.spinnerWorkerUrl
    });
    return { outlet: pageOutlet, onNavigationSettled: refreshFocusedProjection, localization: new RouterLocalizationRefreshController({ ...host, hasOpenModals: () => dependencies.modalPresenter.hasOpenModals() }) };
};

const createRouterComposition = (router: RouterHost, dependencies: RouterDependencies) => {
    const { dom, storage, auth, api, streamManager, state, ResourceTracker, errorHandler, ErrorBoundary, modalPresenter, componentRegistry, getSidebarService } = dependencies;
    const pageContext = new PageContext({ pageId: 'router' });
    const resources = new ResourceTracker();
    const routerBoundary = new ErrorBoundary('Router');
    const navigationMiddleware = createNavigationMiddlewareController();
    const browserNavigation = new RouterBrowserNavigation({
        getWindow,
        getRouteFromHash: () => router.getRouteFromHash(),
        parseHash: getRouteFromHash,
        parseRoute: (route) => router.parseRoute(route),
        getDefaultRoute: () => router.getDefaultRoute(),
        isBrowserNavigationSuspended: () => router.isBrowserNavigationSuspended(),
        claimFocusIntent: () => dependencies.pagePanes.claimFocusIntent(),
        isCurrentFocusIntent: (intent) => dependencies.pagePanes.isCurrentFocusIntent(intent),
        getFocusedPaneId: () => dependencies.pagePanes.getFocusedPane()?.id ?? null,
        navigate: (route, options, intent) => router.navigateBrowser(route, options, intent),
        errorHandler
    });
    const modalCloseOwners = new WeakMap<Element, symbol>();
    const lifecycleDependencies: RouterLifecycleDependencies = {
        dom,
        stateManager: state,
        closeOpenModals: (owner) => (owner ? modalPresenter.closeAll(owner, { force: true, restoreFocus: false, reason: 'navigation' }) : 0),
        prepareModalClose: (owner) => {
            const closeOwner = Symbol('navigation-modal-close');
            const modals = owner
                ? dom
                      .resolveAll(`.${MODAL_ROOT_CLASS}`)
                      .filter((modal) => modalPresenter.isOpen(modal.id) && modalPresenter.getOwnership(modal.id)?.owner === owner)
                      .map((modal) => ({ modal, ownership: modalPresenter.getOwnership(modal.id) }))
                : [];
            const restore = (): void => {
                for (const { modal, ownership } of modals) {
                    if (modalCloseOwners.get(modal) !== closeOwner) continue;
                    modalCloseOwners.delete(modal);
                    if (modalPresenter.getOwnership(modal.id) === ownership && modalPresenter.isOpen(modal.id)) setModalOpenState(modal, true);
                }
            };
            const whenClosed = Promise.all(
                modals.map(
                    ({ modal }) =>
                        new Promise<void>((resolve) => {
                            modalCloseOwners.set(modal, closeOwner);
                            setModalOpenState(modal, false, resolve);
                        })
                )
            ).then(() => undefined);
            return { restore, whenClosed };
        },
        emitRouterEvent
    };
    registerCoreNavigationMiddleware(
        {
            auth,
            storage,
            api,
            emitRouterEvent
        },
        (middleware, options) => useRouterNavigationMiddleware(navigationMiddleware, middleware, options)
    );
    return {
        dom,
        storage,
        auth,
        api,
        streamManager,
        stateManager: state,
        sectionTracker: state.section,
        errorHandler,
        pageContext,
        notifications: pageContext.notifications,
        resources,
        routerBoundary,
        navigationMiddleware,
        browserNavigation,
        componentRegistry,
        getSidebarService,
        createPaneResources: (host: Omit<RouterLocalizationHost, 'hasOpenModals'>) => createPaneResources(dependencies, pageContext, host),
        lifecycleDependencies
    };
};

const reloadHandler = createReloadHandler(getLocation);

export { createRouterComposition, emitRouterEvent, reloadHandler };
