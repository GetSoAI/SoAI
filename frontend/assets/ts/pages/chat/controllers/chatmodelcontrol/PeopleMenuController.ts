/* SoAI - Recipient view, cached people availability and scoped user search [frontend/assets/ts/pages/chat/controllers/chatmodelcontrol/PeopleMenuController.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { isUsernamePrefix } from '@core/users/username.ts';
import type { PeopleEndpoints } from '@core/api/endpoints/peopleChat.ts';
import { waitForTimerDelay } from '@core/concurrency/timerDelay.ts';
import { dom } from '@core/dom/dom.ts';
import { errorHandler } from '@core/errorHandler.ts';
import { ensureError } from '@core/errors/coerce.ts';
import { isAbortError } from '@core/errors/abort.ts';
import { terminateHandledPromise } from '@core/primitives/terminateHandledPromise.ts';
import { createPeopleMenuAccess } from '@pages/chat/controllers/chatmodelcontrol/peopleMenuAccessRuntime.ts';

interface PeopleMenuHost {
    api: Pick<PeopleEndpoints, 'directory' | 'open'>;
    enabled(): boolean;
    ownsSelection(): () => boolean;
    signal(): AbortSignal | null;
    viewer(): Promise<number>;
    navigate(threadId: string): Promise<void>;
    failed(error: Error): void;
}

type Directory = Awaited<ReturnType<PeopleEndpoints['directory']>>;
type PeopleMenuState = { readonly people: readonly Directory['people'][number][]; readonly busy: boolean };

interface PeopleMenuSession {
    readonly menu: HTMLElement;
    render(state: PeopleMenuState | null, query?: string): void;
    transition(view: 'models' | 'users', commit: () => void): void;
}

const SEARCH_DEBOUNCE_MS = 180;
const PERSON_SELECTOR = '.chat-model-menu-list > [data-person-id]';

class PeopleMenuController {
    readonly #host: PeopleMenuHost;
    readonly #access = createPeopleMenuAccess();
    readonly #changed: () => void;
    #known: { available: boolean; page: Directory | null } | null = null;
    #probe: AbortController | null = null;
    #session: PeopleMenuSession | null = null;
    #state: PeopleMenuState | null = null;
    #lookup: AbortController | null = null;
    #observer: IntersectionObserver | null = null;
    #unsubscribe: (() => void) | null = null;
    #selection: AbortController | null = null;
    #modelQuery = '';

    constructor(host: PeopleMenuHost, changed: () => void) {
        this.#host = host;
        this.#changed = changed;
    }

    available(): boolean {
        return this.#host.enabled() && this.#known?.available === true;
    }

    prefetch(): void {
        if (this.#known === null) this.#probeAvailability();
    }

    #probeAvailability(): void {
        if (this.#probe !== null || !this.#host.enabled()) return;
        const probe = new AbortController();
        this.#probe = probe;
        terminateHandledPromise(
            (async (): Promise<void> => {
                try {
                    const page = (await this.#access.allowed(probe.signal)) ? await this.#host.api.directory({ prefix: '' }, probe.signal) : null;
                    if (!probe.signal.aborted) this.#remember(page);
                } catch (error) {
                    if (!isAbortError(error) && !probe.signal.aborted) errorHandler.warn('ChatModelControl', 'People availability lookup failed', ensureError(error));
                } finally {
                    if (this.#probe === probe) this.#probe = null;
                }
            })()
        );
    }

    open(session: PeopleMenuSession): void {
        this.close();
        if (!this.#host.enabled()) return;
        this.#session = session;
        this.#unsubscribe = this.#access.watch((revoked) => {
            if (revoked) this.#remember(null);
            else if (!this.#isFresh()) this.#refresh();
        });
        this.#refresh();
    }

    close(): void {
        this.#unsubscribe?.();
        this.#unsubscribe = null;
        this.#cancelLookup();
        this.#session = null;
        this.#state = null;
        this.#modelQuery = '';
    }

    dispose(): void {
        this.close();
        this.supersede();
        this.#probe?.abort();
        this.#probe = null;
        this.#known = null;
    }

    supersede(): void {
        this.#selection?.abort();
        this.#selection = null;
    }

    back(): void {
        if (this.#state !== null) this.#session?.transition('models', () => this.#showModels());
    }

    search(query: string): void {
        if (this.#state !== null) this.#request(query);
    }

    async activate(button: HTMLElement, query: string, close: () => void): Promise<void> {
        const session = this.#session;
        if (!session || !session.menu.contains(button) || !this.#host.enabled()) return;
        const view = button.dataset['recipientView'];
        if (view === 'users' && this.#state === null && this.available()) {
            this.#modelQuery = query;
            session.transition('users', () => {
                this.#show({ people: this.#known?.page?.people ?? [], busy: false }, '');
                this.#request('', true);
            });
            return;
        }
        if (view === 'models') {
            this.back();
            return;
        }
        const person = this.#state?.people.find((candidate) => String(candidate.id) === button.dataset['personId']);
        const bootId = this.#known?.page?.bootId;
        if (!person || bootId === undefined) return;
        this.supersede();
        const current = this.#host.ownsSelection();
        const lifecycle = this.#host.signal();
        const selection = new AbortController();
        this.#selection = selection;
        close();
        try {
            const id = await this.#host.api.open(person.id, bootId, selection.signal);
            if (!current() || selection.signal.aborted || lifecycle?.aborted || lifecycle !== this.#host.signal() || !this.#host.enabled()) return;
            await this.#host.navigate(id);
        } catch (error) {
            if (!selection.signal.aborted && !lifecycle?.aborted && !isAbortError(error)) this.#host.failed(ensureError(error));
        } finally {
            if (this.#selection === selection) this.#selection = null;
        }
    }

    #isFresh(): boolean {
        const page = this.#known?.page;
        const fences = this.#access.fences();
        return page !== null && page !== undefined && fences !== null && fences.bootId === page.bootId && fences.directory <= page.revision;
    }

    #remember(page: Directory | null): void {
        const available = page !== null && page.people.length > 0;
        const changed = this.#known?.available !== available;
        this.#known = { available, page };
        if (!available && this.#state !== null) this.#session?.transition('models', () => this.#showModels());
        else if (changed) this.#changed();
    }

    #refresh(): void {
        if (this.#state === null) {
            if (!this.#isFresh()) this.#probeAvailability();
            return;
        }
        const input = this.#session ? dom.resolve('.chat-model-menu-search-input', this.#session.menu) : null;
        this.#request(input instanceof HTMLInputElement ? input.value.trim() : '', true);
    }

    #show(state: PeopleMenuState, query?: string): void {
        this.#state = state;
        this.#session?.render(state, query);
    }

    #showModels(): void {
        this.#cancelLookup();
        this.#state = null;
        this.#session?.render(null, this.#modelQuery);
    }

    #cancelLookup(): void {
        this.#lookup?.abort();
        this.#lookup = null;
        this.#observer?.disconnect();
        this.#observer = null;
    }

    #current(signal: AbortSignal): boolean {
        return !signal.aborted && this.#state !== null && this.#session?.menu.isConnected === true && this.#host.enabled();
    }

    #request(query: string, immediate = false): void {
        this.#cancelLookup();
        const lookup = new AbortController();
        this.#lookup = lookup;
        const signal = lookup.signal;
        terminateHandledPromise(
            this.#load(query, immediate, signal).catch((error) => {
                if (!this.#current(signal) || isAbortError(error)) return;
                this.#host.failed(ensureError(error));
                this.#session?.transition('models', () => this.#showModels());
            })
        );
    }

    async #load(query: string, immediate: boolean, signal: AbortSignal): Promise<void> {
        if (query && !immediate) await waitForTimerDelay(this.#session?.menu.ownerDocument.defaultView ?? null, SEARCH_DEBOUNCE_MS, signal);
        if (!this.#current(signal)) return;
        if (!isUsernamePrefix(query)) {
            this.#show({ people: [], busy: false });
            return;
        }
        const prefix = query.toLowerCase();
        const cached = !prefix && this.#isFresh() ? (this.#known?.page ?? null) : null;
        const shown = this.#state;
        if (!cached && shown && !shown.busy) this.#show({ people: shown.people, busy: true });
        const result = cached ?? (await this.#host.api.directory({ prefix }, signal));
        if (!this.#current(signal)) return;
        if (result.people.some((person) => !person.username.startsWith(prefix))) throw new Error('Invalid directory prefix.');
        if (!prefix && !cached) this.#remember(result);
        if (this.#state === null) return;
        this.#show({ people: result.people, busy: false });
        this.#observePages(result, prefix, signal);
    }

    #observePages(first: Directory, prefix: string, signal: AbortSignal): void {
        if (!first.after || !this.#session) return;
        const menu = this.#session.menu;
        const list = dom.resolve('.chat-model-menu-list', menu);
        if (!(list instanceof HTMLElement)) return;
        let after = first.after;
        const people = [...first.people];
        const observe = (): void => {
            const last = dom.resolveAll(PERSON_SELECTOR, menu).at(-1);
            if (last) this.#observer?.observe(last);
        };
        const more = async (): Promise<void> => {
            const viewer = await this.#host.viewer();
            if (!this.#current(signal)) return;
            const page = await this.#host.api.directory({ prefix, after, viewerId: viewer, revision: first.revision, bootId: first.bootId }, signal);
            if (!this.#current(signal)) return;
            if (page.bootId !== first.bootId || page.revision !== first.revision || page.people.some((person) => person.username <= after || !person.username.startsWith(prefix))) throw new Error('Invalid directory continuation.');
            people.push(...page.people);
            this.#show({ people: [...people], busy: false });
            if (page.after) {
                after = page.after;
                observe();
            }
        };
        this.#observer = new IntersectionObserver(
            (entries) => {
                if (!entries.some((entry) => entry.isIntersecting) || !this.#current(signal)) return;
                this.#observer?.disconnect();
                terminateHandledPromise(
                    more().catch((error) => {
                        if (this.#current(signal) && !isAbortError(error)) this.#host.failed(ensureError(error));
                    })
                );
            },
            { root: list }
        );
        observe();
    }
}

export { PeopleMenuController };
export type { PeopleMenuHost, PeopleMenuSession, PeopleMenuState };
