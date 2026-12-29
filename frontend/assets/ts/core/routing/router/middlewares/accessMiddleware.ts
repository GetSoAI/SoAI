/* SoAI - Shared routing access middleware [frontend/assets/ts/core/routing/router/middlewares/accessMiddleware.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { canAccessUiSurface, createAccessContextFromAuth, createAccessRequirement, createRouteAccessRequirement } from '@core/access/accessPolicy.ts';
import { loadWebuiPermissionsSnapshot } from '@core/access/webuiPermissions.ts';
import { navigationResult } from '@core/navigationMiddleware.ts';
import type { NavigationResultType, NavigationContext } from '@core/routing/router/types.ts';
import { canAccessTerminal } from '@core/routing/router/terminalAccessPolicy.ts';
import { enforceInitialModelSetup } from '@core/routing/router/middlewares/modelSetupMiddleware.ts';
import type { ApiService, AuthService } from '@core/routing/router/routerDependencies.ts';

type RouterMiddleware = (context: NavigationContext, next: () => Promise<NavigationResultType>) => Promise<NavigationResultType>;

const buildForbiddenTarget = (component: string | null | undefined): string => (component ? `forbidden?page=${encodeURIComponent(component)}` : 'forbidden');

const createAdminOnlyAccessNavigationMiddleware = (auth: AuthService): RouterMiddleware => {
    return async (context: NavigationContext, next: () => Promise<NavigationResultType>): Promise<NavigationResultType> => {
        if (context.route.component === 'forbidden') {
            return next();
        }
        const requirement = createAccessRequirement({
            authenticated: context.route.auth === true,
            admin: context.route.adminOnly === true
        });
        const accessContext = createAccessContextFromAuth(auth, {
            terminalAllowed: true
        });
        if (!canAccessUiSurface(requirement, accessContext)) {
            return navigationResult.redirect(buildForbiddenTarget(context.route.component), { pushState: true });
        }
        return next();
    };
};

const createRouteActionAccessNavigationMiddleware = (auth: AuthService): RouterMiddleware => {
    return async (context: NavigationContext, next: () => Promise<NavigationResultType>): Promise<NavigationResultType> => {
        let grantedActions: ReadonlySet<string> | null = null;
        if (context.route.component !== 'forbidden' && context.route.actions.length > 0 && !auth.isAdmin()) {
            ({ grantedActions } = await loadWebuiPermissionsSnapshot({ signal: context.signal }));
            const accessContext = createAccessContextFromAuth(auth, { terminalAllowed: true, grantedActions });
            if (!canAccessUiSurface(createRouteAccessRequirement(context.route), accessContext)) {
                return navigationResult.redirect(buildForbiddenTarget(context.route.component), { pushState: true });
            }
        }
        return enforceInitialModelSetup(auth, context, next, grantedActions);
    };
};

const createTerminalAccessNavigationMiddleware = (auth: AuthService, api: ApiService): RouterMiddleware => {
    return async (context: NavigationContext, next: () => Promise<NavigationResultType>): Promise<NavigationResultType> => {
        if (context.route.component !== 'terminal') {
            return next();
        }
        const requirement = createAccessRequirement({
            authenticated: context.route.auth === true,
            terminal: true
        });
        const accessContext = createAccessContextFromAuth(auth, {
            terminalAllowed: await canAccessTerminal(auth, api)
        });
        if (canAccessUiSurface(requirement, accessContext)) {
            return next();
        }
        return navigationResult.redirect(buildForbiddenTarget(context.route.component), { pushState: true });
    };
};

export { createAdminOnlyAccessNavigationMiddleware, createRouteActionAccessNavigationMiddleware, createTerminalAccessNavigationMiddleware };
