/* SoAI - First setup navigation for model workspaces [frontend/assets/ts/core/routing/router/middlewares/modelSetupMiddleware.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { canAccessUiSurface, createAccessContextFromAuth, createRouteAccessRequirement } from '@core/access/accessPolicy.ts';
import { TIMEOUTS } from '@core/constants.ts';
import { loadWebuiPermissionsSnapshot } from '@core/access/webuiPermissions.ts';
import { throwIfAborted } from '@core/errors/abort.ts';
import { i18n } from '@core/i18n/index.ts';
import { canConfigureModels } from '@core/models/pageActions.ts';
import { isModelWorkspace, readInitialModelSetupPending } from '@core/models/initialModelSetup.ts';
import { navigationResult } from '@core/navigationMiddleware.ts';
import { getStreamResources } from '@core/realtime/streammanager/public.ts';
import { WEBUI_MODEL_SETUP } from '@core/realtime/streammanager/resources/ids.ts';
import type { AuthService } from '@core/routing/router/routerDependencies.ts';
import type { NavigationContext, NavigationResultType } from '@core/routing/router/types.ts';
import { showNotification } from '@core/ui/notifications/notifications.ts';

const enforceInitialModelSetup = async (auth: AuthService, context: NavigationContext, next: () => Promise<NavigationResultType>, routeGrants: ReadonlySet<string> | null): Promise<NavigationResultType> => {
    if (context.request.intent === 'close' || !isModelWorkspace(context.route.component, routeGrants)) return next();
    if ((await readInitialModelSetupPending(context.signal)) !== true) return next();
    const background = context.request.presentation === 'background';
    if (background && context.route.component !== 'chat') return navigationResult.block('initial-model-setup');

    const grantedActions = routeGrants ?? (await loadWebuiPermissionsSnapshot({ signal: context.signal, timeoutMs: TIMEOUTS.INITIAL_MODEL_SETUP })).grantedActions;
    throwIfAborted(context.signal);
    if (!isModelWorkspace(context.route.component, grantedActions)) return next();
    if (background) return navigationResult.block('initial-model-setup');
    if (getStreamResources().getResource(WEBUI_MODEL_SETUP) !== true) return next();

    const options = context.request.pushState ? { pushState: true } : { pushState: true, replace: true };
    const page = context.route.getTitle();
    if (canConfigureModels(grantedActions)) {
        showNotification(i18n.t('models.initialSetup.configure', { page }), 'info');
        return navigationResult.redirect('models', options);
    }

    showNotification(i18n.t('models.initialSetup.askAdmin', { page }), 'info');
    const current = context.from?.route;
    const access = createAccessContextFromAuth(auth, { grantedActions });
    if (current?.auth && !isModelWorkspace(current.component, grantedActions) && current.component !== 'forbidden' && canAccessUiSurface(createRouteAccessRequirement(current), access)) {
        return navigationResult.block('initial-model-setup');
    }
    const target = grantedActions.has('SYSTEM_STATUS_READ') ? 'dashboard' : grantedActions.has('MODEL_READ') ? 'models' : 'help';
    return navigationResult.redirect(target, options);
};

export { enforceInitialModelSetup };
