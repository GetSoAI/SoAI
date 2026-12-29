/* SoAI - Private chat pane lifecycle and actions [frontend/assets/ts/pages/chat/controllers/people/PeopleSession.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { updateChatEmptyStateInputHint } from '@pages/chat/controllers/page/dom/emptyState.ts';
import { PeopleLiveSession } from '@pages/chat/controllers/people/PeopleLiveSession.ts';
import { registerBeforeUnloadPrompt, registerDirtyStateGuard } from '@core/navigationGuards.ts';
import { ensureError } from '@core/errors/coerce.ts';
import { requireContentPreviewModalService } from '@core/ui/modals/contentpreview/service.ts';
import type { PeopleFences } from '@core/api/contracts/peopleChat.ts';
import type { PeopleEndpoints } from '@core/api/endpoints/peopleChat.ts';
import { peopleFailureMessage, type PeopleOperation } from '@pages/chat/controllers/people/peopleFailureDomain.ts';

import type { PageFeedback } from '@core/routing/pages/basepagecore/PageFeedback.ts';
import { isAbortError } from '@core/errors/abort.ts';
import { errorHandler } from '@core/errorHandler.ts';
import { i18n } from '@core/i18n/index.ts';
import { terminateHandledPromise } from '@core/primitives/terminateHandledPromise.ts';
import type { PageDom } from '@core/routing/pages/basepagecore/PageDom.ts';
import type { PageMountScope } from '@core/routing/router/types.ts';
import { TimeoutTimer } from '@core/timers/timeoutTimer.ts';

import { type ChatUIManager, PeopleComposerController, type ChatMessageActionData } from '@features/chat/public.ts';
import { PeopleTranscriptController } from '@pages/chat/controllers/people/PeopleTranscriptController.ts';

interface PeoplePane {
    timeline: Pick<ChatUIManager, 'isTimelineAtTail' | 'updateAttachmentsPreview' | 'rememberCurrentConversationScrollPosition' | 'resolveConversationScrollRestoreCursor' | 'prepareConversationScrollRestore' | 'forgetConversationScrollPosition' | 'setAutoScrollEnabled' | 'restoreConversationScrollPosition'>;
    avatar(): string | null;
    messages: Pick<import('@features/chat/public.ts').ChatMessageManager, 'renderMessage' | 'resolveMessageDeletionState' | 'resumePausedDeletesForConversation'>;
    viewer: { id: number; username: string };
    page: PageDom;
    api: PeopleEndpoints;
    owner: PageMountScope;
    threadId: string;
    feedback: Pick<PageFeedback, 'show'>;
    renderEmpty(container: HTMLElement, writable: boolean): void;
    recipient(name: string): void;
    back(): Promise<void>;
    removing?(): boolean;
    inputChanged(input: HTMLTextAreaElement): void;
}

class PeopleSession {
    readonly #controller = new AbortController();
    readonly #signal = this.#controller.signal;
    readonly #host: PeoplePane;
    readonly #surface: HTMLElement;

    readonly input: HTMLTextAreaElement;
    readonly composer: PeopleComposerController;
    readonly #transcript: PeopleTranscriptController;
    readonly #readTimer = new TimeoutTimer(150, () => this.#run(this.#read()));
    #readPosition = 0;
    #request = 0;
    readonly #live: PeopleLiveSession;
    #initialized = false;
    #threadFailure = '';
    #browsing = false;
    get transcript(): PeopleTranscriptController {
        return this.#transcript;
    }
    get api(): PeopleEndpoints {
        return this.#host.api;
    }
    get signal(): AbortSignal {
        return this.#signal;
    }

    async revealPosition(id: string, position: number, signal: AbortSignal): Promise<void> {
        const thread = this.#transcript.thread;
        if (!thread || this.#transcript.get(id)) return;
        const request = this.#request;
        const page = await this.api.messages(thread.id, { mode: 'around', anchor: position }, signal);
        if (signal.aborted || this.#signal.aborted || this.#request !== request || page.thread.revision !== thread.revision || page.thread.bootId !== thread.bootId || page.thread.clearedThrough !== thread.clearedThrough || page.messages[0]?.id !== id) return;
        this.#transcript.apply(page, 'replace');
        this.#browsing = true;
        this.#live.check();
    }
    leaveSearch(): void {
        if (this.#browsing && !this.#signal.aborted) this.#run(this.#refresh());
    }

    constructor(host: PeoplePane) {
        this.#host = host;
        const page = host.page;
        this.#surface = page.requireHTMLElement('.chat-main-container');
        this.#surface.dataset['people'] = host.threadId;
        const input = page.require('.people-text');
        const send = page.require('[data-action="chat:send-or-stop"]');
        if (!(input instanceof HTMLTextAreaElement) || !(send instanceof HTMLButtonElement)) throw new Error('Missing private composer.');
        this.input = input;
        send.disabled = true;
        this.#transcript = new PeopleTranscriptController(page.requireHTMLElement('#chat-messages'), host.viewer, host.threadId, host.avatar, host.messages, this.#renderEmpty, this.#releaseAttachment);
        this.composer = new PeopleComposerController({
            ...host,
            signal: this.#signal,
            input,
            send,
            showNotification: (message, type) => {
                if (!this.#signal.aborted) host.feedback.show(message, type);
            },
            inputChanged: (textarea) => {
                host.inputChanged(textarea);
                if (!this.#transcript.privateMessages.size) this.#syncHint();
            },
            failed: (error) => this.#failed(error, 'draft'),
            refresh: () => this.#refresh()
        });
        const hasUnsavedChanges = () => this.composer.hasUnsavedChanges;
        const releaseGuard = registerDirtyStateGuard(this.canLeave, {
            owner: host.owner,
            hasUnsavedChanges,
            getProtectionRevision: () => this.composer.generation
        });
        const releaseUnload = registerBeforeUnloadPrompt({ scope: this.#surface.ownerDocument.defaultView, hasUnsavedChanges, getMessage: () => i18n.t('common.unsavedChanges') });
        this.#signal.addEventListener(
            'abort',
            () => {
                releaseGuard();
                releaseUnload();
            },
            { once: true }
        );
        const options = { signal: this.#signal };
        const capture = { ...options, capture: true };
        this.#surface.addEventListener(
            'paste',
            (event) => {
                const files = Array.from(event.clipboardData?.files ?? []);
                if (!files.length) return;
                event.preventDefault();
                event.stopImmediatePropagation();
                this.#run(this.composer.transfer(files), 'attachment');
            },
            capture
        );
        for (const type of ['dragover', 'drop'] satisfies (keyof HTMLElementEventMap)[])
            this.#surface.addEventListener(
                type,
                (event) => {
                    if (!event.dataTransfer?.types.includes('Files')) return;
                    event.preventDefault();
                    event.stopImmediatePropagation();
                    if (type === 'drop') this.#run(this.composer.transfer(Array.from(event.dataTransfer.files)), 'attachment');
                },
                capture
            );
        const unsubscribe = this.composer.filesChanged.subscribe(() => {
            host.timeline.updateAttachmentsPreview();
            this.#syncHint();
        });
        this.#signal.addEventListener('abort', unsubscribe, { once: true });
        const area = page.requireHTMLElement('.chat-messages-area');
        area.addEventListener('scroll', () => this.#readTimer.start(), options);
        this.#live = new PeopleLiveSession({
            ...host,
            document: this.#surface.ownerDocument,
            signal: this.#signal,
            atTail: () => this.#initialized && !this.#threadFailure && !this.#transcript.hasNewer && host.timeline.isTimelineAtTail() && !this.#surface.closest('[inert]'),
            changed: (snapshot, refresh) => this.#sync(snapshot, refresh),
            failed: (error) => this.#failed(error, 'thread'),
            revoked: this.removed
        });
    }

    async start(): Promise<void> {
        const { timeline, threadId } = this.#host;
        this.#transcript.clear();
        timeline.setAutoScrollEnabled(!timeline.prepareConversationScrollRestore(threadId));
        await this.#refresh();
        if (!this.#signal.aborted) this.#run(this.#live.start());
    }

    submit(): void {
        this.#run(this.composer.submit(), 'send');
    }

    readonly #renderEmpty = (container: HTMLElement, writable: boolean): void => {
        this.#host.renderEmpty(container, writable);
        this.#syncHint();
    };

    #syncHint(): void {
        updateChatEmptyStateInputHint({ pageDom: this.#host.page }, { hasTextInput: this.composer.hasText, hasAttachments: this.composer.files.length > 0 });
    }

    refreshAvatar(): void {
        const thread = this.#transcript.thread;
        if (!thread) return;
        if (thread.tail === thread.clearedThrough) this.#renderEmpty(this.#transcript.root, thread.writable);
        else this.#transcript.apply({ thread, messages: [] }, 'changes');
    }

    reveal(): void {
        this.#live.check();
        this.#readTimer.start();
    }

    async #sync(snapshot: PeopleFences, refresh: boolean): Promise<void> {
        const current = this.#transcript.thread;
        const thread = snapshot.thread;
        if (!thread) return;
        if (current && snapshot.bootId !== current.bootId) {
            this.#transcript.clear();
            this.#initialized = false;
            this.#readPosition = 0;
        }
        if (!current || !this.#initialized || this.#threadFailure || thread.archive > current.archiveRevision || snapshot.directory !== current.directoryRevision || thread.revision > current.revision) await this.#refresh(thread.revision);
        if (this.#signal.aborted) return;
        this.#readPosition = Math.max(this.#readPosition, thread.read);
        await this.composer.reconcile(thread.draft, refresh).catch((error) => this.#failed(ensureError(error), 'draft'));
        this.#readTimer.start();
    }

    #run(action: Promise<void>, scope: PeopleOperation = 'thread'): void {
        terminateHandledPromise(action.catch((error) => this.#failed(ensureError(error), scope)));
    }

    readonly removed = (): void => {
        if (this.#signal.aborted) return;
        this.#host.timeline.forgetConversationScrollPosition(this.#host.threadId);
        this.composer.revoke();
        this.#controller.abort();
        this.#reset();
        this.#run(this.#host.back());
    };

    #failed(error: Error, scope: PeopleOperation): void {
        if (this.#signal.aborted || isAbortError(error)) return;
        const message = peopleFailureMessage(error, scope);
        if (!message) return this.removed();
        if (scope === 'thread' && message === this.#threadFailure) return;
        if (scope === 'thread') {
            this.#threadFailure = message;
            this.#live.syncFocus();
        }
        this.#host.feedback.show(message, 'error');
        errorHandler.warn('People', 'Private chat operation failed', error);
    }

    requestWindow(direction: 'before' | 'after'): void {
        this.#run(this.#transcript.loadWindow(this.api, direction, this.#signal), 'history');
    }

    async #refresh(upper?: number): Promise<void> {
        const host = this.#host;
        const request = ++this.#request;
        const initial = !this.#initialized;
        try {
            const current = this.#transcript.thread;
            const changes = current && upper !== undefined && upper >= current.revision ? await this.#transcript.changes(host.api, current, upper, this.#signal) : null;
            if (this.#signal.aborted || request !== this.#request) return;
            let page = changes ?? (await host.api.messages(host.threadId, { mode: 'tail' }, this.#signal));
            if (this.#signal.aborted || request !== this.#request) return;
            if (initial) {
                const cursor = host.timeline.resolveConversationScrollRestoreCursor(host.threadId);
                if (cursor && cursor.id > page.thread.clearedThrough && cursor.id < (page.messages[0]?.position ?? 0)) {
                    page = await host.api.messages(host.threadId, { mode: 'around', anchor: Math.max(page.thread.clearedThrough + 1, cursor.id - 10) }, this.#signal);
                    if (this.#signal.aborted || request !== this.#request) return;
                }
                if (cursor && !page.messages.some((row) => row.position === cursor.id && row.created === cursor.createdAtMs)) {
                    host.timeline.forgetConversationScrollPosition(host.threadId);
                    host.timeline.prepareConversationScrollRestore(host.threadId);
                }
            }
            const thread = page.thread;
            if (initial) {
                await this.composer.load(thread.bootId, thread.writable);
                if (this.#signal.aborted || request !== this.#request) return;
                this.#transcript.clear();
                this.#initialized = true;
            }
            this.#transcript.apply(page, changes ? 'changes' : 'replace');
            if (this.#threadFailure) {
                this.#threadFailure = '';
                this.#live.syncFocus();
            }
            if (!changes) this.#browsing = false;
            this.#readPosition = Math.max(this.#readPosition, thread.readPosition);
            const name = thread.title ?? thread.username ?? i18n.t('chat.people.deletedAccount');
            host.recipient(name);
            if (initial) host.timeline.restoreConversationScrollPosition();
            this.composer.setWritable(thread.writable);
            this.#readTimer.start();
        } catch (error) {
            if (this.#signal.aborted || request !== this.#request) return;
            if (!this.#initialized) this.#transcript.clear();
            this.#failed(ensureError(error), 'thread');
        }
    }

    async #read(): Promise<void> {
        this.#live.syncFocus();
        const thread = this.#transcript.thread;
        if (!thread || !this.#live.focused || !this.#surface.isConnected || this.#surface.closest('[inert]')) return;
        const position = this.#transcript.observed();
        if (position <= this.#readPosition) return;
        const result = await this.#host.api.read(thread.id, thread.bootId, position, this.#signal);
        this.#readPosition = Math.max(this.#readPosition, result.position);
    }

    messageAction(id: string): ChatMessageActionData['participant'] {
        const thread = this.#transcript.thread;
        const message = this.#transcript.get(id);
        if (!thread || !message || this.#signal.aborted) return;
        return {
            message,
            threadId: thread.id,
            attachment: (fileId: string) => this.api.attachment(thread.id, fileId),
            remove: async () => {
                if (!thread.writable || message.authorId !== this.#host.viewer.id) throw new Error('Message unavailable.');
                const revision = await this.api.deleteMessage(thread.id, thread.bootId, message.id, message.revision);
                const current = this.#transcript.thread;
                if (!this.#signal.aborted && current?.bootId === thread.bootId && current.revision < revision) await this.#refresh(revision);
            }
        };
    }

    readonly #releaseAttachment = (id: string): void => {
        const { owner, api, threadId } = this.#host;
        requireContentPreviewModalService().close({ owner, downloadUrl: api.attachment(threadId, id) });
    };

    #reset(): void {
        this.#readTimer.stop();
        this.#transcript.clear();
        for (const file of this.composer.files) this.#releaseAttachment(file.id);
        this.input.value = '';
        this.input.disabled = true;
        this.#host.timeline.updateAttachmentsPreview();
    }
    readonly canLeave = async (): Promise<boolean> => {
        if (!this.composer.hasUnsavedChanges) return true;
        try {
            return await this.composer.prepareToLeave();
        } catch (error) {
            this.#failed(ensureError(error), 'draft');
            return false;
        }
    };
    dispose(): void {
        if (!this.#signal.aborted) this.#host.timeline.rememberCurrentConversationScrollPosition();
        this.#host.messages.resumePausedDeletesForConversation(this.#host.threadId);
        this.#controller.abort();
        this.#reset();
        delete this.#surface.dataset['people'];
    }
}
export { PeopleSession };
