/* SoAI - MCP pending save coordinator [frontend/assets/ts/features/settings/mcp/mcpSaveCoordinatorController.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import type { SaveUnitResult } from '@core/save/public.ts';
import type { McpRootsManager } from '@features/settings/mcp/mcpRoots.ts';
import type { McpSearchKeysManager } from '@features/settings/mcp/mcpSearchKeys.ts';
import type { McpServersManager } from '@features/settings/mcp/mcpServers.ts';

interface McpSaveCoordinator {
    hasChanges: () => boolean;
    arePendingChangesValid: () => boolean;
    savePendingChanges: () => Promise<SaveUnitResult>;
}

const createMcpSaveCoordinator = (dependencies: { servers: McpServersManager; roots: McpRootsManager; searchKeys: McpSearchKeysManager; reload: () => Promise<boolean> }): McpSaveCoordinator => {
    const computeDirtyState = (): { servers: boolean; roots: boolean; searchKeys: boolean } => ({
        servers: dependencies.servers.hasPendingChanges(),
        roots: dependencies.roots.hasPendingChanges(),
        searchKeys: dependencies.searchKeys.hasPendingChanges()
    });

    return {
        hasChanges: (): boolean => {
            const dirty = computeDirtyState();
            return dirty.servers || dirty.roots || dirty.searchKeys;
        },
        arePendingChangesValid: (): boolean => {
            const dirty = computeDirtyState();
            if (dirty.servers && !dependencies.servers.isPendingChangesValid()) {
                return false;
            }
            if (dirty.searchKeys && !dependencies.searchKeys.isPendingChangesValid()) {
                return false;
            }
            if (dirty.roots && !dependencies.roots.isPendingChangesValid()) {
                return false;
            }
            return true;
        },
        savePendingChanges: async (): Promise<SaveUnitResult> => {
            const dirty = computeDirtyState();
            if ((dirty.servers && !dependencies.servers.validatePendingChanges()) || (dirty.searchKeys && !dependencies.searchKeys.validatePendingChanges()) || (dirty.roots && !dependencies.roots.validatePendingChanges())) return { type: 'stop' };
            const server = dirty.servers ? await dependencies.servers.saveServer() : null;
            const keySaved = dirty.searchKeys && (await dependencies.searchKeys.saveSearchKey());
            const rootSaved = dirty.roots && (await dependencies.roots.saveRoot());
            if ((server?.shouldReload || keySaved || rootSaved) && !(await dependencies.reload())) return { type: 'continue-degraded' };
            if (server?.completed === false || (dirty.searchKeys && !keySaved) || (dirty.roots && !rootSaved)) return { type: 'stop' };
        }
    };
};

export { createMcpSaveCoordinator };
export type { McpSaveCoordinator };
