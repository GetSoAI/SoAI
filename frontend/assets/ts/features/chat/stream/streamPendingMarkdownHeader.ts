/* SoAI - Bounded active Markdown header presentation [frontend/assets/ts/features/chat/stream/streamPendingMarkdownHeader.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { AnimationFrameRenderQueue } from '@core/animations/renderQueue.ts';
import { TimeoutTimer } from '@core/timers/timeoutTimer.ts';
import { monotonicMs } from '@core/time/clock.ts';
import type { StreamingMarkdownPresentationOptions } from '@core/richtextrenderer/streamingMarkdownPresentation.ts';
import type { StreamingElementCache } from '@features/chat/stream/streamDomCache.ts';
import type { StreamMessageManager } from '@features/chat/stream/streamMessageRenderingContracts.ts';
import { hasTerminalAssistantState } from '@features/chat/message/assistantTerminalState.ts';
import { isChatMessageDomOwnedByLiveContainer } from '@features/chat/message/messageDomOwnership.ts';

type PendingMarkdownHeader = {
    cached: StreamingElementCache;
    headerKey: string;
    startedAtMs: number;
    source: string;
    runKey: string | null;
    epoch: number;
    tail: HTMLElement | null;
    release: () => void;
    timer: TimeoutTimer;
    queue: AnimationFrameRenderQueue<void>;
    onAbort: () => void;
};

const pendingHeaders = new WeakMap<StreamingElementCache, PendingMarkdownHeader>();
const pendingHeadersByTail = new WeakMap<HTMLElement, PendingMarkdownHeader>();
const HEADER_WAIT_MS = 2000;

const cancelPendingMarkdownHeader = (cached: StreamingElementCache): void => {
    const pending = pendingHeaders.get(cached);
    if (!pending) return;
    pending.timer.stop();
    pending.queue.dispose();
    cached.presentationSignal?.removeEventListener('abort', pending.onAbort);
    pendingHeaders.delete(cached);
    if (pending.tail !== null && pendingHeadersByTail.get(pending.tail) === pending) pendingHeadersByTail.delete(pending.tail);
};

const resolveStreamingHeaderPresentation = (cached: StreamingElementCache, messageManager: StreamMessageManager, source: string, release: () => void): StreamingMarkdownPresentationOptions => {
    let pending = pendingHeaders.get(cached) ?? (cached.streamTextTail === null ? undefined : pendingHeadersByTail.get(cached.streamTextTail));
    const epoch = messageManager.getWorkerRenderEpoch();
    if (pending && (pending.runKey !== cached.activeStreamTextRunKey || pending.epoch !== epoch || pending.tail !== cached.streamTextTail || pending.cached.presentationSignal !== cached.presentationSignal || pending.cached.conversationId !== cached.conversationId || pending.cached.messageDomId !== cached.messageDomId || !source.startsWith(pending.source))) {
        cancelPendingMarkdownHeader(pending.cached);
        pending = undefined;
    }
    if (pending) {
        pendingHeaders.delete(pending.cached);
        pending.cached = cached;
        pendingHeaders.set(cached, pending);
        pending.source = source;
        pending.release = release;
    }
    return {
        holdAmbiguousHeader: (headerKey) => cached.presentationSignal?.aborted !== true && (pending === undefined || pending.headerKey !== headerKey || monotonicMs() - pending.startedAtMs < HEADER_WAIT_MS),
        onPendingHeader: (headerKey) => {
            if (headerKey === null || cached.presentationSignal?.aborted === true) {
                cancelPendingMarkdownHeader(cached);
                return;
            }
            if (pending?.headerKey === headerKey) return;
            cancelPendingMarkdownHeader(cached);
            const isCurrent = () => {
                const owner = created.cached;
                return pendingHeaders.get(owner) === created && owner.isPresentationCurrent?.() !== false && owner.presentationSignal?.aborted !== true && (owner.message === null || !hasTerminalAssistantState(owner.message)) && owner.messagesArea !== null && isChatMessageDomOwnedByLiveContainer({ liveContainer: owner.messagesArea, messageRoot: owner.messageRoot, messageDomId: owner.messageDomId, messageText: owner.messageText }) && created.runKey === owner.activeStreamTextRunKey && created.epoch === messageManager.getWorkerRenderEpoch() && created.source === owner.richTextProjection?.source && created.tail === owner.streamTextTail && created.tail?.isConnected === true && owner.streamText?.contains(created.tail) === true;
            };
            const queue = new AnimationFrameRenderQueue<void>({
                label: 'StreamingMarkdownHeader',
                merge: () => undefined,
                isDisposed: () => pendingHeaders.get(created.cached) !== created || created.cached.presentationSignal?.aborted === true,
                render: () => {
                    if (!isCurrent()) {
                        cancelPendingMarkdownHeader(created.cached);
                        return;
                    }
                    try {
                        created.release();
                    } finally {
                        created.cached.presentationSignal?.removeEventListener('abort', created.onAbort);
                    }
                }
            });
            const timer = new TimeoutTimer(HEADER_WAIT_MS, () => {
                if (isCurrent()) queue.schedule(undefined);
                else cancelPendingMarkdownHeader(created.cached);
            });
            const onAbort = () => cancelPendingMarkdownHeader(created.cached);
            const created: PendingMarkdownHeader = { cached, headerKey, startedAtMs: monotonicMs(), source, runKey: cached.activeStreamTextRunKey, epoch, tail: cached.streamTextTail, release, timer, queue, onAbort };
            pending = created;
            pendingHeaders.set(cached, pending);
            if (created.tail !== null) pendingHeadersByTail.set(created.tail, created);
            cached.presentationSignal?.addEventListener('abort', onAbort, { once: true });
            timer.start();
        }
    };
};

export { cancelPendingMarkdownHeader, resolveStreamingHeaderPresentation };
