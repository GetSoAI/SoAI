/* SoAI - Studio workspace reconciliation on system socket events [frontend/assets/ts/pages/studio/services/workspaceConnectionDomain.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import type { ApiClient } from '@core/api/service.ts';
import type { StudioPageController } from '@pages/studio/controllers/StudioPageController.ts';
import type { StudioPageHost } from '@pages/studio/contracts/hostDomain.ts';

type ReadAccount = ApiClient['webui']['users']['current'];

const studioWorkspaceConnectionHandlers = (account: Awaited<ReturnType<ReadAccount>> | null, readAccount: ReadAccount, { controller, host }: { controller: StudioPageController; host: StudioPageHost }, reconnect: () => void) => {
    let revision = account?.identityRevision ?? 0;
    const invalidate = (userId: number, identityRevision: number): boolean => {
        if (!host.isCurrent() || account?.id !== userId || identityRevision <= revision) return false;
        revision = identityRevision;
        controller.media.clear();
        controller.reloadCatalog();
        return true;
    };
    return {
        connected: async (): Promise<void> => {
            if (!host.isCurrent()) return;
            reconnect();
            const current = await readAccount({ signal: host.signal() });
            invalidate(current.id, current.identityRevision);
        },
        workspaceChanged: ({ userId, identityRevision }: { userId: number; identityRevision: number }): void => {
            if (invalidate(userId, identityRevision)) reconnect();
        }
    };
};

export { studioWorkspaceConnectionHandlers };
