/* SoAI - Pending persisted message delete ownership [frontend/assets/ts/features/chat/message/messageDeleteUndoPendingRegistry.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { buildPersistedMessageCursorKey } from '@features/chat/message/persistedMessageIdentity.ts';
import { normalizeMessageDomId } from '@features/chat/message/messageDomIds.ts';
import type { MessageCursor } from '@features/chat/storage/storageModels.ts';

type TimerHost = {
    setTimeout: (callback: (() => void) | undefined, delay: number) => number | null;
    clearTimer: (timerId: number) => void;
};

type MessageDeletionState = 'undoable' | 'committing' | null;
type DeleteCountdownHold = 'pointer' | 'focus';

type PendingDeleteDescriptor = {
    remove?: () => Promise<void>;
    targetKey: string;
    cursor: MessageCursor | null;
    renderIdentity: string;
    nonce: string;
    timerId: number | null;
    state: Exclude<MessageDeletionState, null>;
    holds: Set<DeleteCountdownHold>;
    presentationReady: boolean;
};

class ChatMessageDeleteUndoPendingRegistry {
    readonly #pendingByConversationKey = new Map<string, Map<string, PendingDeleteDescriptor>>();
    #nextNonceId = 1;
    #navigationWaiting = false;
    readonly #deleteDelayMs: number;
    readonly #onChange: () => void;
    readonly #onCommitTimer: (conversationKey: string, targetKey: string, nonce: string) => void;
    readonly #timers: TimerHost;

    constructor(dependencies: { deleteDelayMs: number; onCommitTimer: (conversationKey: string, targetKey: string, nonce: string) => void; onChange: () => void; timers: TimerHost }) {
        this.#deleteDelayMs = dependencies.deleteDelayMs;
        this.#onCommitTimer = dependencies.onCommitTimer;
        this.#timers = dependencies.timers;
        this.#onChange = dependencies.onChange;
    }

    dispose(): void {
        for (const pendingByCursor of this.#pendingByConversationKey.values()) {
            for (const descriptor of pendingByCursor.values()) {
                if (descriptor.timerId !== null) this.#timers.clearTimer(descriptor.timerId);
            }
        }
        this.#pendingByConversationKey.clear();
    }

    hasPendingDeletes(): boolean {
        return this.#pendingByConversationKey.size > 0;
    }

    setNavigationWaiting(waiting: boolean): void {
        if (this.#navigationWaiting === waiting) return;
        this.#navigationWaiting = waiting;
        for (const [conversationKey, pending] of this.#pendingByConversationKey) {
            for (const [targetKey, descriptor] of pending) {
                if (descriptor.state !== 'undoable' || descriptor.holds.size === 0) continue;
                if (waiting) this.#schedule(conversationKey, targetKey, descriptor);
                else this.#pause(descriptor);
            }
        }
    }

    isConversationActive(conversationKey: string): boolean {
        return this.#pendingByConversationKey.has(conversationKey);
    }

    listUndoable(conversationKey: string): readonly PendingDeleteDescriptor[] {
        const pending = this.#pendingByConversationKey.get(conversationKey);
        return pending ? Array.from(pending.values()).filter((descriptor) => descriptor.state === 'undoable') : [];
    }

    getUndoable(conversationKey: string, messageDomId: string): PendingDeleteDescriptor | null {
        const descriptor = this.#resolveByRenderIdentity(conversationKey, messageDomId)?.descriptor;
        return descriptor?.state === 'undoable' ? descriptor : null;
    }

    resolveDeletionState(conversationKey: string, messageDomId: string): MessageDeletionState {
        return this.#resolveByRenderIdentity(conversationKey, messageDomId)?.descriptor.state ?? null;
    }

    requestDelete(conversationKey: string, messageDomId: string, cursor: MessageCursor | null, remove?: () => Promise<void>): string | null {
        const renderIdentity = normalizeMessageDomId(messageDomId);
        if (!renderIdentity) return null;
        const targetKey = cursor === null ? `local:${renderIdentity}` : `persisted:${buildPersistedMessageCursorKey(cursor)}`;
        const pendingByCursor = this.#pendingByConversationKey.get(conversationKey) ?? new Map<string, PendingDeleteDescriptor>();
        if (pendingByCursor.has(targetKey)) return null;
        const nonce = this.#createNonce();
        pendingByCursor.set(targetKey, { ...(remove ? { remove } : {}), targetKey, cursor: cursor === null ? null : { ...cursor }, renderIdentity, nonce, timerId: null, state: 'undoable', holds: new Set(), presentationReady: false });
        this.#pendingByConversationKey.set(conversationKey, pendingByCursor);
        return nonce;
    }

    markPresented(conversationKey: string, messageDomId: string, nonce: string): void {
        const resolved = this.#resolveByRenderIdentity(conversationKey, messageDomId);
        if (resolved === null || resolved.descriptor.nonce !== nonce || resolved.descriptor.state === 'committing') return;
        resolved.descriptor.presentationReady = true;
        this.#schedule(conversationKey, resolved.targetKey, resolved.descriptor);
    }

    undoDelete(conversationKey: string, messageDomId: string, expectedNonce?: string): boolean {
        const resolved = this.#resolveByRenderIdentity(conversationKey, messageDomId);
        if (resolved === null || (expectedNonce !== undefined && resolved.descriptor.nonce !== expectedNonce) || resolved.descriptor.state === 'committing') return false;
        this.#remove(conversationKey, resolved.targetKey, resolved.descriptor);
        return true;
    }

    setCountdownHold(conversationKey: string, messageDomId: string, hold: DeleteCountdownHold, active: boolean): void {
        const resolved = this.#resolveByRenderIdentity(conversationKey, messageDomId);
        if (resolved === null || resolved.descriptor.state === 'committing') return;
        const { descriptor, targetKey } = resolved;
        if (active) {
            if (descriptor.holds.has(hold)) return;
            descriptor.holds.add(hold);
            if (!this.#navigationWaiting) this.#pause(descriptor);
        } else if (descriptor.holds.delete(hold) && !this.#navigationWaiting) {
            this.#schedule(conversationKey, targetKey, descriptor);
        }
    }

    resumeAllPaused(conversationKey: string): void {
        const pendingByCursor = this.#pendingByConversationKey.get(conversationKey);
        if (!pendingByCursor) return;
        for (const [targetKey, descriptor] of pendingByCursor) {
            if (descriptor.holds.size === 0 || descriptor.state === 'committing') continue;
            descriptor.holds.clear();
            this.#schedule(conversationKey, targetKey, descriptor);
        }
    }

    commitIfCurrent(conversationKey: string, targetKey: string, nonce: string): PendingDeleteDescriptor | null {
        const descriptor = this.#pendingByConversationKey.get(conversationKey)?.get(targetKey);
        if (descriptor?.nonce !== nonce) return null;
        return this.commit(conversationKey, descriptor);
    }

    deferIfCurrent(conversationKey: string, targetKey: string, nonce: string): void {
        const descriptor = this.#pendingByConversationKey.get(conversationKey)?.get(targetKey);
        if (descriptor?.nonce === nonce && descriptor.state === 'undoable') this.#schedule(conversationKey, targetKey, descriptor);
    }

    commit(conversationKey: string, descriptor: PendingDeleteDescriptor): PendingDeleteDescriptor | null {
        if (this.#pendingByConversationKey.get(conversationKey)?.get(descriptor.targetKey) !== descriptor || descriptor.state === 'committing') return null;
        if (descriptor.timerId !== null) this.#timers.clearTimer(descriptor.timerId);
        descriptor.timerId = null;
        descriptor.state = 'committing';
        return descriptor;
    }

    settle(conversationKey: string, targetKey: string): void {
        const descriptor = this.#pendingByConversationKey.get(conversationKey)?.get(targetKey) ?? null;
        if (descriptor !== null) this.#remove(conversationKey, targetKey, descriptor);
    }

    #pause(descriptor: PendingDeleteDescriptor): void {
        if (descriptor.timerId !== null) this.#timers.clearTimer(descriptor.timerId);
        descriptor.timerId = null;
        if (descriptor.presentationReady) descriptor.nonce = this.#createNonce();
    }

    #schedule(conversationKey: string, targetKey: string, descriptor: PendingDeleteDescriptor): void {
        if (!descriptor.presentationReady || (!this.#navigationWaiting && descriptor.holds.size > 0)) return;
        if (descriptor.timerId !== null) this.#timers.clearTimer(descriptor.timerId);
        const nonce = this.#createNonce();
        descriptor.nonce = nonce;
        descriptor.timerId = this.#timers.setTimeout(() => this.#onCommitTimer(conversationKey, targetKey, nonce), this.#deleteDelayMs);
    }

    #resolveByRenderIdentity(conversationKey: string, messageDomId: string): { targetKey: string; descriptor: PendingDeleteDescriptor } | null {
        const renderIdentity = normalizeMessageDomId(messageDomId);
        if (!renderIdentity) return null;
        const pendingByCursor = this.#pendingByConversationKey.get(conversationKey);
        if (!pendingByCursor) return null;
        for (const [targetKey, descriptor] of pendingByCursor) {
            if (descriptor.renderIdentity === renderIdentity) return { targetKey, descriptor };
        }
        return null;
    }

    #remove(conversationKey: string, cursorKey: string, descriptor: PendingDeleteDescriptor): void {
        if (descriptor.timerId !== null) this.#timers.clearTimer(descriptor.timerId);
        const pendingByCursor = this.#pendingByConversationKey.get(conversationKey);
        if (!pendingByCursor) return;
        pendingByCursor.delete(cursorKey);
        if (pendingByCursor.size === 0) this.#pendingByConversationKey.delete(conversationKey);
        this.#onChange();
    }

    #createNonce(): string {
        const nonce = this.#nextNonceId;
        this.#nextNonceId += 1;
        return String(nonce);
    }
}

export { ChatMessageDeleteUndoPendingRegistry };
export type { DeleteCountdownHold, MessageDeletionState, PendingDeleteDescriptor };
