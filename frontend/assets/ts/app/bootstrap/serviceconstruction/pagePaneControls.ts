/* SoAI - Pane target composition using registered routes and the shared access policy [frontend/assets/ts/app/bootstrap/serviceconstruction/pagePaneControls.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import type { AuthManager } from '@core/auth/public.ts';
import { loadWebuiPermissionsSnapshot } from '@core/access/webuiPermissions.ts';
import { WebuiPermissionsUnavailableError } from '@core/access/permissionFailure.ts';
import { canAccessUiSurface, createAccessContextFromAuth, createRouteAccessRequirement, type UiAccessContext } from '@core/access/accessPolicy.ts';
import { createSidebarStaticConfig } from '@core/layout/sidebar/adapters.ts';
import { getVisibleSidebarConfig } from '@core/layout/sidebar/service.ts';
import type { RouteEntry } from '@core/routeregistry/contracts.ts';
import { getRouteRegistry } from '@core/routeregistry/service.ts';
import { PagePaneControls, type PagePaneControlsDependencies } from '@core/pagepanes/controls.ts';

const resolvePagePaneTargets = (routes: readonly RouteEntry[], access: UiAccessContext): RouteEntry[] => routes.filter((route) => route.auth && !route.layout.exclusive && route.reconstruction !== null && route.reconstruction !== undefined && !route.path.includes(':') && route.sidebar?.activateOnNavigation !== false && canAccessUiSurface(createRouteAccessRequirement(route), access));

const createBootstrapPagePaneControls = (dependencies: Omit<PagePaneControlsDependencies, 'readTargets' | 'auth'> & { readonly auth: AuthManager }): PagePaneControls =>
    new PagePaneControls({
        ...dependencies,
        readTargets: async (signal) => {
            try {
                const permissions = await loadWebuiPermissionsSnapshot({ signal });
                const access = createAccessContextFromAuth(dependencies.auth, { grantedActions: permissions.grantedActions, terminalAllowed: dependencies.auth.isAdmin() || permissions.grantedActions.has('TERMINAL_USE') });
                const config = createSidebarStaticConfig();
                const visible = getVisibleSidebarConfig(config.defaultSidebarConfig, config.adminOnlyItems, dependencies.auth.user, permissions.grantedActions);
                const registry = getRouteRegistry();
                const sidebarRoutes = visible.flatMap((entry) => {
                    if (entry.type !== 'page' || !entry.id) return [];
                    const route = registry[entry.id];
                    if (!route) throw new Error('Pane target requires its registered sidebar route');
                    return [route];
                });
                const targets = resolvePagePaneTargets([...sidebarRoutes, ...Object.values(registry).filter((route) => !route.sidebar?.include)], access);
                return { type: 'ready', targets };
            } catch (error) {
                if (error instanceof WebuiPermissionsUnavailableError) return { type: 'unavailable', error };
                throw error;
            }
        }
    });

export { createBootstrapPagePaneControls, resolvePagePaneTargets };
