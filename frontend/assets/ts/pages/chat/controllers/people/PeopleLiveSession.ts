/* SoAI - People viewer and thread WebSocket lifetime [frontend/assets/ts/pages/chat/controllers/people/PeopleLiveSession.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { decodePeopleFences, type PeopleFences } from '@core/api/contracts/peopleChat.ts';
import { getAuthManager } from '@core/auth/public.ts';
import { ensureError } from '@core/errors/coerce.ts';
import { isLifecycleCancellationError } from '@core/errors/lifecycleCancellation.ts';
import { isPageTerminating } from '@core/lifecycle/pageTermination.ts';
import { terminateHandledPromise } from '@core/primitives/terminateHandledPromise.ts';
import { getStreamResources, getStreamSubscriptions } from '@core/realtime/streammanager/public.ts';
import { PEOPLE_CHAT } from '@core/realtime/streammanager/resources/ids.ts';
import type { PageMountScope } from '@core/routing/router/types.ts';
import { TimeoutTimer } from '@core/timers/timeoutTimer.ts';
import { requestWebSocketSnapshotRecord } from '@core/websocketclient/snapshotPayload.ts';

interface LiveHost {
    threadId: string;
    atTail(): boolean;
    signal: AbortSignal;
    owner: PageMountScope;
    document: Document;
    changed(snapshot: PeopleFences, refresh: boolean): Promise<void>;
    failed(error: Error): void;
    revoked(): void;
}

class PeopleLiveSession {
    readonly #host: LiveHost;
    readonly #timer = new TimeoutTimer(15000, () => this.check());
    #pending = false;
    #again = false;
    #active = false;
    #focused = false;
    #refresh = true;

    constructor(host: LiveHost) {
        this.#host = host;
    }

    async start(): Promise<void> {
        const { owner, document, signal, revoked } = this.#host;
        const subscriptions = getStreamSubscriptions();
        const resources = getStreamResources();
        const changed = () => {
            this.#refresh = true;
            this.check();
        };
        const release = subscriptions.subscribeResourceState(
            PEOPLE_CHAT,
            (snapshot) => {
                if (signal.aborted) return;
                if (snapshot.authoritativeReason === 'library-access-denied') revoked();
                else if (snapshot.status === 'ready') this.check();
                else if (snapshot.status === 'disconnected' || snapshot.status === 'error') this.#refresh = true;
            },
            { ensureStart: false, immediate: false }
        );
        const detach = owner.presentation.subscribe(changed);
        const logout = getAuthManager().onLogout(revoked);
        document.defaultView?.addEventListener('focus', changed, { signal });
        document.defaultView?.addEventListener('blur', changed, { signal });
        document.addEventListener('visibilitychange', changed, { signal });
        signal.addEventListener(
            'abort',
            () => {
                this.#timer.stop();
                if (this.#focused && owner.admission.isCurrent() && !isPageTerminating()) {
                    terminateHandledPromise(
                        requestWebSocketSnapshotRecord(PEOPLE_CHAT, { 'thread_id': this.#host.threadId, focused: false }, {}).catch((error) => {
                            if (!isLifecycleCancellationError(error)) this.#host.failed(ensureError(error));
                        })
                    );
                }
                detach();
                logout();
                release();
            },
            { once: true }
        );
        try {
            await resources.ensureResourceStarted(PEOPLE_CHAT, { signal, throwOnError: true });
        } finally {
            this.#active = !signal.aborted;
            if (this.#active) this.#timer.start();
        }
        await this.#update();
    }

    check(): void {
        if (!this.#active || this.#host.signal.aborted || isPageTerminating()) return;
        terminateHandledPromise(
            this.#update().catch((error) => {
                if (!isLifecycleCancellationError(error)) this.#host.failed(ensureError(error));
            })
        );
    }

    syncFocus(): void {
        if (this.#focused !== this.#viewingTail) this.check();
    }

    get #viewingTail(): boolean {
        return this.focused && this.#host.atTail();
    }

    get focused(): boolean {
        const { document, owner, signal } = this.#host;
        return !signal.aborted && owner.admission.isCurrent() && owner.presentation.isVisible() && owner.presentation.isFocused() && !document.hidden && document.hasFocus();
    }

    async #update(): Promise<void> {
        const host = this.#host;
        if (host.signal.aborted || !host.owner.admission.isCurrent()) return;
        if (this.#pending) {
            this.#again = true;
            return;
        }
        this.#pending = true;
        this.#timer.stop();
        try {
            const focused = this.#viewingTail;
            if (focused) this.#focused = true;
            const result = await requestWebSocketSnapshotRecord(PEOPLE_CHAT, { 'thread_id': host.threadId, focused }, { signal: host.signal });
            if (host.signal.aborted) return;
            this.#focused = focused;
            const fences = decodePeopleFences(result);
            if ((fences.thread?.id ?? null) !== host.threadId) throw new Error('Invalid People snapshot scope.');
            const resources = getStreamResources();
            const viewer = resources.getResource(PEOPLE_CHAT);
            if (viewer && (viewer.bootId !== fences.bootId || viewer.directory < fences.directory || viewer.catalog < fences.catalog || viewer.notifications !== fences.notifications)) resources.invalidate(PEOPLE_CHAT, 'people-viewer-changed');
            const refresh = this.#refresh;
            this.#refresh = false;
            await host.changed(fences, refresh);
        } catch (error) {
            this.#refresh = true;
            throw ensureError(error);
        } finally {
            this.#pending = false;
            if (!host.signal.aborted) this.#timer.start(this.#again ? 60 : 15000);
            this.#again = false;
        }
    }
}
export { PeopleLiveSession };
