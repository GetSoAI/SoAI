/* SoAI - Viewer-scoped private sidebar pages [frontend/assets/ts/pages/chat/controllers/people/PeopleCatalogController.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { APIError } from '@core/apiError.ts';
import { normalizeColor } from '@core/ui/colorToolkitBase.ts';

import { ResourceRecoverySupervisor } from '@core/realtime/streammanager/resources/resourceRecoverySupervisor.ts';
import { DEFAULT_RECONCILIATION_POLICY } from '@core/realtime/streammanager/resources/resourceReconciliationPolicy.ts';
import { peopleAccessLost } from '@pages/chat/controllers/people/peopleFailureDomain.ts';
import { getAuthManager } from '@core/auth/public.ts';
import { hasWebuiAction } from '@core/access/webuiPermissions.ts';
import type { PeopleFences } from '@core/api/contracts/peopleChat.ts';
import type { PeopleEndpoints } from '@core/api/endpoints/peopleChat.ts';
import { errorHandler } from '@core/errorHandler.ts';
import { ensureError } from '@core/errors/coerce.ts';
import { isLifecycleCancellationError } from '@core/errors/lifecycleCancellation.ts';
import { i18n } from '@core/i18n/index.ts';
import { terminateHandledPromise } from '@core/primitives/terminateHandledPromise.ts';
import type { PageMountScope } from '@core/routing/router/types.ts';
import { getStreamResources, getStreamSubscriptions } from '@core/realtime/streammanager/public.ts';
import { PEOPLE_CHAT } from '@core/realtime/streammanager/resources/ids.ts';
import type { ChatConversationState, PeopleRow } from '@pages/chat/state/ChatConversationStateManager.ts';

import { TimeoutTimer } from '@core/timers/timeoutTimer.ts';
import type { ArchivedEntry } from '@pages/chat/controllers/modals/archivedconversations/types.ts';
import type { ParticipantTitle } from '@pages/chat/state/chatConversationRenameState.ts';

type CatalogPage = Awaited<ReturnType<PeopleEndpoints['catalog']>>;

const sameCatalog = (left: CatalogPage, right: CatalogPage): boolean => left.bootId === right.bootId && left.revision === right.revision && left.directoryRevision === right.directoryRevision;

interface CatalogHost {
    api: PeopleEndpoints;
    viewerId: number;
    state: ChatConversationState;
    list: HTMLElement;
    owner: PageMountScope;

    refresh(): Promise<void>;
}

class PeopleCatalogController {
    readonly #host: CatalogHost;
    readonly #controller = new AbortController();
    readonly #signal = this.#controller.signal;
    #current: CatalogPage | null = null;

    #request = 0;
    readonly #freshness = new TimeoutTimer(30000, () => {
        if (this.#host.state.peopleSession || !this.#host.owner.presentation.isVisible()) this.#freshness.start();
        else getStreamResources().invalidate(PEOPLE_CHAT, 'people-catalog-refresh');
    });
    readonly #recovery = new ResourceRecoverySupervisor(DEFAULT_RECONCILIATION_POLICY);
    #connection: AbortController | null = null;

    constructor(host: CatalogHost) {
        this.#host = host;
    }

    async start(): Promise<void> {
        const host = this.#host;
        const signal = this.#signal;
        this.#recovery.setLiveDemand(true);
        const logout = getAuthManager().onLogout(() => this.dispose());
        signal.addEventListener('abort', logout, { once: true });
        host.list.ownerDocument.defaultView?.addEventListener('focus', this.reconnect, { signal });
        await this.#connect();
    }

    readonly reconnect = (): void => {
        terminateHandledPromise(this.#connect());
    };

    async #connect(): Promise<void> {
        if (this.#signal.aborted || this.#connection) return;
        this.#recovery.cancel();
        const request = this.#request;
        const connection = new AbortController();
        const signal = connection.signal;
        this.#connection = connection;
        try {
            const granted = await hasWebuiAction('PEOPLE_CHAT', { signal });
            if (signal.aborted) return;
            if (!granted) return this.#disconnect(false);
            const resources = getStreamResources();
            const release = getStreamSubscriptions().subscribeResourceState(
                PEOPLE_CHAT,
                (snapshot) => {
                    if (signal.aborted) return;
                    if (snapshot.authoritativeReason === 'library-access-denied') return this.#disconnect(false);
                    if (snapshot.status === 'error' || snapshot.status === 'disconnected') return this.#disconnect(true);
                    const fences = resources.getResource(PEOPLE_CHAT);
                    if (snapshot.status === 'ready' && fences && fences === snapshot.value) {
                        terminateHandledPromise(
                            this.#sync(fences).catch((error) => {
                                if (!signal.aborted) this.#failed(ensureError(error));
                            })
                        );
                    }
                },
                { ensureStart: false, immediate: false }
            );
            signal.addEventListener(
                'abort',
                () => {
                    release();
                    this.#freshness.stop();
                },
                { once: true }
            );
            await resources.ensureResourceStarted(PEOPLE_CHAT, { signal, throwOnError: true });
            const fences = resources.getResource(PEOPLE_CHAT);
            if (!signal.aborted && fences && request === this.#request) await this.#sync(fences);
        } catch (error) {
            if (!signal.aborted) this.#failed(ensureError(error));
        }
    }

    participant(key: string): ParticipantTitle | null {
        const row = this.#host.state.peopleRows.find((entry) => entry.key === key);
        const catalog = this.#current;
        const thread = catalog?.threads.find((entry) => entry.id === row?.threadId);
        return thread && catalog ? participantActions(this.#host.api, thread, catalog.bootId, this.#signal, this.#host.state) : null;
    }

    async open(key: string): Promise<void> {
        const host = this.#host;
        const row = host.state.peopleRows.find((entry) => entry.key === key);
        if (!row || !host.owner.admission.isCurrent()) return;
        if (row.threadId) return host.state.recipients?.open(row.threadId);
        if (row.key === 'people:retry') return this.#connect();
        const source = this.#current;
        const signal = this.#connection?.signal;
        if (source?.before && signal && (await this.#append(source, false, this.#request, signal)) && source === this.#current) await this.#render();
    }

    async archived(signal: AbortSignal, modalSignal: AbortSignal): Promise<ArchivedEntry[]> {
        if (!(await hasWebuiAction('PEOPLE_CHAT', { signal }))) return [];
        const page = await this.#host.api.catalog({ archived: true }, signal);
        while (page.before) {
            if (!(await this.#append(page, true, null, signal))) return [];
        }
        return page.threads.map((thread) => {
            const participant = participantActions(this.#host.api, thread, page.bootId, modalSignal, this.#host.state);
            return { id: participant.key, title: participant.title, participant, color: thread.color, isFavorite: thread.favorite, messageCount: thread.tail - thread.clearedThrough };
        });
    }

    async #append(source: CatalogPage, archived: boolean, request: number | null, signal: AbortSignal): Promise<boolean> {
        const before = source.before;
        if (before === null) return false;
        const { api, viewerId } = this.#host;
        const page = await api.catalog({ archived, viewerId, revision: source.revision, directoryRevision: source.directoryRevision, bootId: source.bootId, before }, signal);
        if (signal.aborted || (request !== null && request !== this.#request) || source.before !== before) return false;
        if (!sameCatalog(page, source) || page.threads.some((thread) => thread.order >= before)) throw new Error('Invalid People catalog continuation.');
        source.threads.push(...page.threads);
        source.before = page.before;
        return true;
    }

    async #range(request: number, signal: AbortSignal): Promise<CatalogPage> {
        const previous = this.#current;
        const page = await this.#host.api.catalog({ archived: false }, signal);
        if (!previous || previous.bootId !== page.bootId) return page;
        const selected = previous.threads.find((thread) => thread.id === this.#host.state.peopleThreadId);
        while (page.before && !signal.aborted && request === this.#request) {
            if (page.threads.length >= previous.threads.length && (!selected || page.before <= selected.order || page.threads.some((thread) => thread.id === selected.id))) break;
            if (!(await this.#append(page, false, request, signal))) break;
        }
        return page;
    }

    async #sync(fences: PeopleFences): Promise<void> {
        this.#freshness.start();
        const current = this.#current;
        if (current && current.revision === fences.catalog && current.directoryRevision === fences.directory && current.bootId === fences.bootId) return this.#recovery.markHealthy();
        const request = ++this.#request;
        const signal = this.#connection?.signal;
        if (!signal || signal.aborted) return;
        for (let attempt = 0; attempt < 2; attempt++) {
            try {
                const active = await this.#range(request, signal);
                if (signal.aborted || request !== this.#request) return;

                this.#recovery.markHealthy();
                this.#current = active;

                return this.#render();
            } catch (error) {
                if (signal.aborted || request !== this.#request) return;
                const failure = ensureError(error);
                if (!(failure instanceof APIError && failure.status === 409)) throw failure;
            }
        }
        throw new Error('Private conversation catalog changed during refresh.');
    }

    async #render(): Promise<void> {
        const rows: PeopleRow[] = [];
        const page = this.#current;
        if (page) {
            for (const thread of page.threads) {
                const subtitle = thread.unread ? i18n.t('chat.people.title') : !thread.writable ? i18n.t('chat.people.readOnly') : i18n.t('chat.conversation.messageCount', { count: thread.tail - thread.clearedThrough });
                rows.push({ key: 'people:' + thread.id, color: normalizeColor(thread.color), favorite: thread.favorite, title: thread.title ?? thread.username ?? i18n.t('chat.people.deletedAccount'), subtitle, threadId: thread.id });
            }
            if (page.before) rows.push({ key: 'people:older', title: i18n.t('chat.attachments.showMore'), subtitle: i18n.t('chat.configuration.people'), threadId: null });
        }
        this.#host.state.peopleRows = rows;
        await this.#host.refresh();
    }

    #failed(error: Error): void {
        if (this.#signal.aborted || isLifecycleCancellationError(error)) return;
        const denied = peopleAccessLost(error);
        if (!denied && !this.#recovery.attemptCount) errorHandler.warn('PeopleCatalogController', 'Private conversation list unavailable', error);
        this.#disconnect(!denied);
    }

    #disconnect(retry: boolean): void {
        this.#connection?.abort();
        this.#connection = null;
        this.#request++;
        if (this.#signal.aborted) return;
        if (retry) {
            this.#recovery.schedule(() => !this.#signal.aborted, this.reconnect);
            if (this.#current) return;
        } else {
            this.#current = null;
        }
        const rows = this.#host.state.peopleRows;
        if (retry ? rows[0]?.key === 'people:retry' : !rows.length) return;
        this.#host.state.peopleRows = retry ? [{ key: 'people:retry', title: i18n.t('common.retry'), subtitle: i18n.t('chat.errors.conversationLoadFailed'), threadId: null }] : [];
        terminateHandledPromise(this.#host.refresh().catch((error) => this.#failed(ensureError(error))));
    }

    dispose(): void {
        this.#controller.abort();
        this.#connection?.abort();
        this.#recovery.dispose();
        this.#host.state.peopleRows = [];
    }
}

const participantActions = (api: PeopleEndpoints, thread: CatalogPage['threads'][number], bootId: string, signal: AbortSignal, state: ChatConversationState): ParticipantTitle => {
    const { id } = thread;
    let { archived, title, color, favorite, archiveRevision } = thread;
    const label = title ?? thread.username ?? i18n.t('chat.people.deletedAccount');
    const update = async (changes: Partial<Parameters<PeopleEndpoints['updateMember']>[3]>): Promise<void> => {
        const settings = { archived, title, color, favorite, ...changes };
        archiveRevision = await api.updateMember(id, bootId, archiveRevision, settings, signal);
        ({ archived, title, color, favorite } = settings);
    };
    return {
        key: 'people:' + id,
        title: label,
        get removing(): boolean {
            return state.removingPeopleThreads.has(id);
        },
        save: (value) => update({ title: value }),
        color: (value) => update({ color: value?.toLowerCase() || null }),
        favorite: () => update({ favorite: !favorite }),
        archive: () => update({ archived: !archived }),
        prepareRemoval: async () => {
            const removing = state.removingPeopleThreads;
            if (removing.has(id)) return null;
            const active = () => (state.peopleThreadId === id ? state.peopleSession : null);
            const session = active();
            if (session && !(await session.canLeave())) return null;
            const generation = session?.composer.generation;
            const draft = await api.draft(id, signal);
            if (signal.aborted || draft.bootId !== bootId) return null;
            const revision = archiveRevision;
            return async () => {
                if (signal.aborted || session !== active() || removing.has(id) || generation !== session?.composer.generation || session?.composer.hasUnsavedChanges) return false;
                removing.add(id);
                try {
                    session?.composer.setWritable(!session.input.readOnly);
                    await api.removeThread(id, revision, draft, signal);
                    active()?.removed();
                    return true;
                } finally {
                    removing.delete(id);
                    const current = active();
                    if (current && !current.signal.aborted) current.composer.setWritable(!current.input.readOnly);
                }
            };
        }
    };
};

export { PeopleCatalogController, participantActions };
