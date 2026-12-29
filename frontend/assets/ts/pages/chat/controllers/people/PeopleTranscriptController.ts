/* SoAI - Private transcript revision and scroll ownership [frontend/assets/ts/pages/chat/controllers/people/PeopleTranscriptController.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { clearStaleCurrentConversationStatusNodes } from '@pages/chat/controllers/page/dom/emptyState.ts';
import { captureReorderMotion } from '@core/animations/reorderMotion.ts';
import { boundRenderMessages } from '@core/chat/messageWindow.ts';
import type { PeopleMessage, PeopleThread } from '@core/api/contracts/peopleChat.ts';
import type { PeopleEndpoints } from '@core/api/endpoints/peopleChat.ts';
import { ConversationMessageDomReconcileController, type PreparedConversationEntry } from '@pages/chat/controllers/page/renderer/ConversationMessageDomReconcileController.ts';
import type { ConversationRenderCache } from '@pages/chat/state/ChatViewStateManager.ts';
import { ChatUIManager, readMessagesAreaVisibleInsets, type ChatMessageManager } from '@features/chat/public.ts';
import { measureLayoutBox } from '@core/layout/elementGeometry.ts';

type TranscriptPage = Awaited<ReturnType<PeopleEndpoints['messages']>>;

class PeopleTranscriptController {
    readonly #messages = new Map<string, PeopleMessage>();
    readonly #cache: ConversationRenderCache;
    readonly #history: HTMLElement;
    readonly #viewer: { id: number; username: string };
    #thread: PeopleThread | null = null;

    readonly #avatar: () => string | null;
    #paging = false;
    #viewerAvatar: string | null = null;
    constructor(
        history: HTMLElement,
        viewer: { id: number; username: string },
        threadId: string,
        avatar: () => string | null,
        private readonly renderer: Pick<ChatMessageManager, 'renderMessage' | 'resolveMessageDeletionState'>,
        private readonly renderEmpty: (container: HTMLElement, writable: boolean) => void,
        private readonly releaseAttachment: (id: string) => void
    ) {
        this.#avatar = avatar;
        this.#viewer = viewer;
        this.#history = history;
        this.#cache = { conversationKey: threadId, viewState: 'messages', domIdsInOrder: [], renderSignatureByDomId: new Map() };
    }

    get privateMessages(): ReadonlyMap<string, PeopleMessage> {
        return this.#messages;
    }
    get root(): HTMLElement {
        return this.#history;
    }
    get thread(): PeopleThread | null {
        return this.#thread;
    }
    get first(): number {
        return this.#messages.get(this.#cache.domIdsInOrder[0] ?? '')?.position ?? 0;
    }
    get last(): number {
        return this.#messages.get(this.#cache.domIdsInOrder.at(-1) ?? '')?.position ?? this.#thread?.clearedThrough ?? 0;
    }
    get hasNewer(): boolean {
        return this.last < (this.#thread?.tail ?? 0);
    }
    get(id: string): PeopleMessage | undefined {
        return this.#messages.get(id);
    }
    clear(): void {
        for (const message of this.#messages.values()) {
            for (const file of message.files) this.releaseAttachment(file.id);
        }
        this.#messages.clear();
        this.#cache.renderSignatureByDomId.clear();
        this.#cache.domIdsInOrder = [];
        this.#cache.viewState = 'messages';
        this.#thread = null;
        this.#history.replaceChildren();
    }

    async loadWindow(api: PeopleEndpoints, direction: 'before' | 'after', signal: AbortSignal): Promise<void> {
        const thread = this.#thread;
        if (!thread || this.#paging || signal.aborted || (direction === 'before' ? this.first <= thread.clearedThrough + 1 : !this.hasNewer)) return;
        this.#paging = true;
        try {
            const anchor = direction === 'before' ? this.first : this.last;
            const page = await api.messages(thread.id, { mode: direction, anchor }, signal);
            if (!signal.aborted && this.#thread === thread && page.thread.bootId === thread.bootId && page.thread.revision === thread.revision && page.thread.clearedThrough === thread.clearedThrough) this.apply(page, direction);
        } finally {
            this.#paging = false;
        }
    }

    async changes(api: PeopleEndpoints, current: PeopleThread, upper: number, signal: AbortSignal): Promise<TranscriptPage | null> {
        if (upper === current.revision) {
            const thread = await api.detail(current.id, signal);
            if (thread.bootId !== current.bootId || thread.revision !== upper || thread.clearedThrough !== current.clearedThrough) return null;
            return { thread, messages: [], complete: true, cursor: null };
        }
        const messages: PeopleMessage[] = [];
        let anchor = current.revision;
        for (let attempt = 0; attempt < 5; attempt++) {
            const page = await api.messages(current.id, { mode: 'changes', anchor, upper }, signal);
            if (signal.aborted || page.thread.bootId !== current.bootId || page.thread.revision < upper || page.thread.clearedThrough !== current.clearedThrough) return null;
            if (page.thread.revision > upper) {
                upper = page.thread.revision;
                anchor = current.revision;
                messages.length = 0;
                continue;
            }
            for (const row of page.messages) {
                if (row.revision <= anchor || row.revision > upper) throw new TypeError('Invalid People change order.');
                anchor = row.revision;
                messages.push(row);
            }
            if (page.messages.length && page.cursor !== anchor) throw new TypeError('Invalid People change cursor.');
            if (page.complete) {
                if (anchor !== upper && current.clearedThrough > 0) return null;
                if (anchor !== upper || new Set(messages.map((message) => message.id)).size !== messages.length) throw new TypeError('Invalid People revision interval.');
                return { ...page, messages };
            }
        }
        return null;
    }

    apply(page: Pick<TranscriptPage, 'thread' | 'messages'>, mode: 'replace' | 'changes' | 'before' | 'after'): void {
        const { thread, messages } = page;
        if (thread.id !== this.#cache.conversationKey || messages.some((message) => message.authorId !== thread.peerId && message.authorId !== this.#viewer.id)) throw new Error('Incorrect private message scope.');
        if (this.#thread && (thread.bootId !== this.#thread.bootId || thread.revision < this.#thread.revision)) throw new Error('Private transcript changed.');
        const scroller = this.#history.closest<HTMLElement>('.chat-messages-area');
        if (!scroller) return;
        const existing = ConversationMessageDomReconcileController.resolveExistingMessageNodes(this.#history);
        const appending = this.#thread !== null && thread.tail > this.#thread.tail && !this.hasNewer;
        const motion = appending ? captureReorderMotion(this.#history) : null;
        const anchor = ChatUIManager.preserveTimelinePosition(scroller, existing.entriesInOrder, appending);
        const merged = mode === 'replace' ? new Map<string, PeopleMessage>() : new Map(this.#messages);
        const first = this.first;
        const last = this.last;
        const hasNewer = this.hasNewer;
        for (const message of messages) {
            if (mode === 'changes' && (message.position < first || (hasNewer && message.position > last))) continue;
            const previous = merged.get(message.id);
            if (!previous || previous.revision < message.revision) merged.set(message.id, message);
        }
        const sorted = [...merged.values()].sort((left, right) => left.position - right.position);
        if (sorted.some((message, index) => index > 0 && message.position !== (sorted[index - 1]?.position ?? 0) + 1)) throw new Error('Noncontiguous private transcript.');
        const anchorPosition = anchor.id ? this.#messages.get(anchor.id)?.position : undefined;
        const retainStart = mode === 'before' || (mode === 'changes' && anchorPosition !== undefined && anchorPosition <= first + messages.length);
        const ordered = boundRenderMessages(sorted, retainStart ? 'before' : 'after');
        const signatures = new Map<string, string>();
        const prepared = new Map<string, PreparedConversationEntry>();
        const avatar = this.#avatar();
        if (avatar !== this.#viewerAvatar || thread.peerAvatar !== this.#thread?.peerAvatar) this.#cache.renderSignatureByDomId.clear();
        this.#viewerAvatar = avatar;
        const entries = ordered.map((message): { type: 'person'; domId: string } => {
            const deletionState = message.deleted ? null : this.renderer.resolveMessageDeletionState(thread.id, message.id);
            const signature = JSON.stringify([deletionState, message.revision, thread.username, thread.writable]);
            signatures.set(message.id, signature);
            if (!existing.byId.has(message.id) || this.#cache.renderSignatureByDomId.get(message.id) !== signature) prepared.set(message.id, { markup: this.renderer.renderMessage({ deletionState, message, thread, viewer: this.#viewer, avatar }) });
            return { type: 'person', domId: message.id };
        });
        const result = ConversationMessageDomReconcileController.reconcileConversationDom({ container: this.#history, renderEntries: entries, renderSignatureByDomId: signatures, expectedDomIds: new Set(signatures.keys()), existing, cache: this.#cache, isCurrentStreaming: false, preparedEntriesByDomId: prepared });
        if (ordered.length === 0 && thread.tail === thread.clearedThrough) {
            if (this.#cache.viewState !== 'empty' || this.#thread?.writable !== thread.writable) this.renderEmpty(this.#history, thread.writable);
            this.#cache.viewState = 'empty';
        } else if (this.#cache.viewState === 'empty') {
            clearStaleCurrentConversationStatusNodes(this.#history);
            this.#cache.viewState = 'messages';
        }
        for (const previous of this.#messages.values()) {
            if (!previous.files.length) continue;
            const current = signatures.has(previous.id) ? merged.get(previous.id) : undefined;
            if (current === previous) continue;
            for (const file of previous.files) {
                if (!current?.files.some((item) => item.id === file.id && item.name !== null)) this.releaseAttachment(file.id);
            }
        }
        this.#messages.clear();
        for (const message of ordered) this.#messages.set(message.id, message);
        this.#cache.domIdsInOrder = [...signatures.keys()];
        this.#cache.renderSignatureByDomId = signatures;
        this.#thread = thread;
        anchor.restore(result.finalNodesByDomId);
        motion?.play(this.#history, false);
    }

    observed(): number {
        const scroller = this.#history.closest<HTMLElement>('.chat-messages-area');
        if (!scroller) return 0;
        const viewport = measureLayoutBox(scroller);
        const insets = readMessagesAreaVisibleInsets(scroller);
        const top = viewport.top + insets.top;
        const bottom = viewport.bottom - insets.bottom;
        if (bottom <= top) return 0;
        let position = 0;
        for (const node of this.#history.children) {
            if (!(node instanceof HTMLElement)) continue;
            const message = this.#messages.get(node.dataset['id'] ?? '');
            if (!message || message.authorId === this.#viewer.id || message.deleted) continue;
            const box = measureLayoutBox(node);
            if (box.height > 0 && box.bottom > top && box.top < bottom) position = Math.max(position, message.position);
        }
        return position;
    }
}

export { PeopleTranscriptController };
