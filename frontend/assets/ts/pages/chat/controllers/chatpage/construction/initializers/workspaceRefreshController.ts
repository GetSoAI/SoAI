/* SoAI - Mounted Chat workspace reconciliation [frontend/assets/ts/pages/chat/controllers/chatpage/construction/initializers/workspaceRefreshController.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { getAuthManager } from '@core/auth/public.ts';
import { LatestRequestController } from '@core/concurrency/latestRequest.ts';
import { waitForTimerDelay } from '@core/concurrency/timerDelay.ts';
import { runWithAbortSignalScope } from '@core/errors/abort.ts';
import { ensureError } from '@core/errors/coerce.ts';
import { terminateHandledPromise } from '@core/primitives/terminateHandledPromise.ts';
import { WEBSOCKET_EVENT_CONTRACTS } from '@core/realtime/eventcontracts/registry.ts';
import { createWebSocketContractBinding, subscribeManagedWebSocketContracts } from '@core/realtime/websocketBatchSubscription.ts';
import { isChatConversationSettingsWritable, parseConversationWorkspacePathConfig, type Conversation } from '@features/chat/public.ts';
import type { ChatControllerInitializationContext, Logger } from '@pages/chat/controllers/chatpage/construction/initializers/contracts.ts';

const bindWorkspaceRefresh = (page: ChatControllerInitializationContext, logger: Logger): void => {
    const lifetime = new AbortController();
    page.page.pageResources.track(() => lifetime.abort());
    const { signal } = lifetime;
    const owner = page.page.services.mountScope;
    const workspaceRefresh = new LatestRequestController();
    const appliedGenerations = new WeakMap<Conversation, number>();
    let workspaceGeneration = 0;
    let lastWorkspaceRevision = 0;
    const refreshWorkspace = async (): Promise<void> => {
        const conversation = page.sessions.conversationView.current();
        if (signal.aborted || !owner.admission.isCurrent() || !isChatConversationSettingsWritable(conversation)) return;
        const conversationId = conversation.id;
        const generation = workspaceGeneration;
        if ((appliedGenerations.get(conversation) ?? 0) === generation) return;
        try {
            const applied = await workspaceRefresh.runLatest((run) =>
                runWithAbortSignalScope([signal, run.signal], async (requestSignal) => {
                    for (let attempt = 0; attempt < 2; attempt += 1) {
                        if (requestSignal.aborted || !owner.admission.isCurrent() || page.sessions.conversationView.current()?.id !== conversationId) return false;
                        const ownsUpdate = page.state.preferences.captureWorkspaceUpdate(conversationId);
                        try {
                            const config = await page.platform.api.webui.chat.workspacePath.getConfig(conversationId, { signal: requestSignal, cache: 'no-store', timeoutMs: 5000 });
                            if (requestSignal.aborted || !owner.admission.isCurrent() || page.sessions.conversationView.current()?.id !== conversationId) return false;
                            if (ownsUpdate()) {
                                page.state.preferences.updateWorkspacePath(conversationId, parseConversationWorkspacePathConfig(config));
                                return true;
                            }
                        } catch (error) {
                            if (requestSignal.aborted) return false;
                            if (attempt === 1) throw ensureError(error);
                        }
                        if (attempt === 0) await waitForTimerDelay(page.platform.dom.getDocument().defaultView, 250, requestSignal);
                    }
                    return false;
                })
            );
            if (applied) appliedGenerations.set(conversation, generation);
        } catch (error) {
            if (!signal.aborted && owner.admission.isCurrent()) logger('warn', 'Chat workspace refresh failed', ensureError(error));
        }
    };
    page.page.pageResources.track(page.state.conversationState.subscribeSelection(() => terminateHandledPromise(refreshWorkspace())));
    const documentRef = page.platform.dom.getDocument();
    page.page.pageResources.on(documentRef, 'visibilitychange', () => {
        if (documentRef.visibilityState === 'visible') terminateHandledPromise(refreshWorkspace());
    });
    subscribeManagedWebSocketContracts({
        label: 'ChatWorkspace',
        signal,
        events: [
            createWebSocketContractBinding({
                contract: WEBSOCKET_EVENT_CONTRACTS.lifecycle.connected,
                handler: () => {
                    workspaceGeneration = page.state.preferences.invalidateAccountWorkspaceReads();
                    return refreshWorkspace();
                }
            }),
            createWebSocketContractBinding({
                contract: WEBSOCKET_EVENT_CONTRACTS.lifecycle.userWorkspaceChanged,
                handler: ({ userId, identityRevision }) => {
                    if (getAuthManager().getCurrentUser()?.id !== userId || identityRevision < lastWorkspaceRevision) return;
                    if (identityRevision > lastWorkspaceRevision) {
                        lastWorkspaceRevision = identityRevision;
                        workspaceGeneration = page.state.preferences.invalidateAccountWorkspaceReads();
                    }
                    return refreshWorkspace();
                }
            })
        ]
    });
};

export { bindWorkspaceRefresh };
