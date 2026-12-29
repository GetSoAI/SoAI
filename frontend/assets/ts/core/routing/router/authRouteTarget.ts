/* SoAI - Shared routing auth route target [frontend/assets/ts/core/routing/router/authRouteTarget.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { canAccessUiSurface, createAccessContextFromAuth, createRouteAccessRequirement, type AuthAccessSource } from '@core/access/accessPolicy.ts';
import { WebuiPermissionsUnavailableError } from '@core/access/permissionFailure.ts';
import { loadWebuiPermissionsSnapshot } from '@core/access/webuiPermissions.ts';
import { createAbortError, throwIfAborted } from '@core/errors/abort.ts';
import type { AuthService, StorageService } from '@core/routing/router/routerDependencies.ts';
import { errorHandler } from '@core/errorHandler.ts';
import { ensureError } from '@core/errors/coerce.ts';
import { getRouteRegistry, getSidebarNavigationBlueprint, type RouteEntry } from '@core/routeregistry/service.ts';
import { isObject, isString } from '@core/typeGuards.ts';
import type { NavigationRouterHost } from '@core/routing/router/types.ts';

const AUTH_ROUTE_LOGIN = 'login';
const AUTH_ROUTE_WIZARD = 'wizard';
const DEFAULT_AUTHENTICATED_ROUTE = 'dashboard';

const getAccessibleLandingPages = (auth: AuthAccessSource, grantedActions: ReadonlySet<string>): RouteEntry[] => {
    const registry = getRouteRegistry();
    const access = createAccessContextFromAuth(auth, { grantedActions, terminalAllowed: grantedActions.has('TERMINAL_USE') });
    return getSidebarNavigationBlueprint().flatMap(({ id }) => {
        const route = registry[id];
        return route && ((access.isAuthenticated && access.isAdmin) || canAccessUiSurface(createRouteAccessRequirement(route), access)) ? [route] : [];
    });
};

const resolveDefaultAuthenticatedRoute = (pageId: string | null, pages: readonly RouteEntry[]): RouteEntry => {
    const selected = pages.find((page) => page.id === pageId) ?? pages[0];
    if (!selected) throw new Error('No accessible sidebar page for authenticated navigation');
    return selected;
};

const loadDefaultAuthenticatedRoute = async (auth: Pick<AuthService, 'isAdmin' | 'isAuthenticated' | 'authEpoch'>, storage: Pick<StorageService, 'getDefaultPage'>, signal?: AbortSignal): Promise<string> => {
    throwIfAborted(signal);
    if (!auth.isAuthenticated) return AUTH_ROUTE_LOGIN;
    const epoch = auth.authEpoch;
    let grantedActions: ReadonlySet<string> = new Set();
    if (!auth.isAdmin()) {
        try {
            ({ grantedActions } = await loadWebuiPermissionsSnapshot({ signal }));
        } catch (error) {
            if (!(error instanceof WebuiPermissionsUnavailableError)) throw error;
            errorHandler.warn('Router', 'Permissions unavailable while choosing the default page', error);
        }
    }
    throwIfAborted(signal);
    if (auth.authEpoch !== epoch) throw createAbortError('Authentication changed during default page selection');
    const pages = getAccessibleLandingPages(auth, grantedActions);
    return resolveDefaultAuthenticatedRoute(storage.getDefaultPage(), pages).path;
};

const isAuthRouteComponent = (component: string): boolean => component === AUTH_ROUTE_LOGIN || component === AUTH_ROUTE_WIZARD;

const normalizeRequestedRoute = (router: NavigationRouterHost, route: string | null | undefined): string | null => {
    if (!isString(route) || !route.trim()) {
        return null;
    }
    const trimmedRoute = route.trim();
    let parsedRoute: ReturnType<NavigationRouterHost['parseRoute']>;
    try {
        parsedRoute = router.parseRoute(trimmedRoute);
    } catch (error) {
        errorHandler.warn('Router', 'Ignoring invalid requested route while resolving authenticated target', ensureError(error));
        return null;
    }
    if (!isObject(parsedRoute)) {
        return null;
    }
    const routeEntry = parsedRoute['route'];
    if (!isObject(routeEntry)) {
        return null;
    }
    return isAuthRouteComponent(routeEntry['component']) ? null : trimmedRoute;
};

const resolveAuthenticatedRouteTarget = (router: NavigationRouterHost, storage: Pick<StorageService, 'getRedirectAfterLogin' | 'clearRedirectAfterLogin'>, currentRoute: string | null, signal?: AbortSignal): string | Promise<string> => {
    const redirect = normalizeRequestedRoute(router, storage.getRedirectAfterLogin());
    if (redirect) {
        storage.clearRedirectAfterLogin();
        return redirect;
    }
    return normalizeRequestedRoute(router, currentRoute) ?? router.getDefaultRoute(signal);
};

export { AUTH_ROUTE_LOGIN, AUTH_ROUTE_WIZARD, DEFAULT_AUTHENTICATED_ROUTE, getAccessibleLandingPages, isAuthRouteComponent, loadDefaultAuthenticatedRoute, normalizeRequestedRoute, resolveAuthenticatedRouteTarget, resolveDefaultAuthenticatedRoute };
