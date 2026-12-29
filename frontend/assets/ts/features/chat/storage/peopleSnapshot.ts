/* SoAI - Viewer-scoped transcript projection for Chat exports [frontend/assets/ts/features/chat/storage/peopleSnapshot.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import type { PeopleThread, PeopleMessage } from '@core/api/contracts/peopleChat.ts';
import type { PeopleEndpoints } from '@core/api/endpoints/peopleChat.ts';
import { throwIfAborted } from '@core/errors/abort.ts';
import { i18n } from '@core/i18n/index.ts';
import type { Conversation } from '@features/chat/storage/storageModels.ts';
import { ConversationSnapshotChangedError } from '@features/chat/storage/conversationSnapshotLoading.ts';
type PeopleReader = Pick<PeopleEndpoints, 'messages' | 'detail'>;

const snapshotVersion = (thread: PeopleThread): string => [thread.bootId, thread.revision, thread.archiveRevision, thread.clearedThrough, thread.directoryRevision].join(':');

const visitPeopleSnapshot = async (api: PeopleReader, id: string, signal: AbortSignal, visitPage: (messages: PeopleMessage[]) => Promise<boolean>, includeSettings = false): Promise<PeopleThread> => {
    let page = await api.messages(id, { mode: 'tail' }, signal);
    const { thread } = page;
    const verify = (next: PeopleThread) => {
        if (next.bootId !== thread.bootId || next.revision !== thread.revision || next.tail !== thread.tail || next.clearedThrough !== thread.clearedThrough || (includeSettings && snapshotVersion(next) !== snapshotVersion(thread))) throw new ConversationSnapshotChangedError();
    };
    let position = thread.tail;
    while (true) {
        throwIfAborted(signal);
        verify(page.thread);
        for (const message of page.messages.toReversed()) {
            if (message.position !== position--) throw new Error('Invalid private history position');
        }
        if (!(await visitPage(page.messages))) break;
        if (page.complete) {
            if (position !== thread.clearedThrough) throw new Error('Missing private history');
            break;
        }
        if (!page.messages.length || page.cursor !== position + 1) throw new Error('Invalid private history cursor');
        page = await api.messages(id, { mode: 'before', anchor: page.cursor }, signal);
    }
    verify(await api.detail(id, signal));
    throwIfAborted(signal);
    return thread;
};

const readPeopleExport = async (api: PeopleReader, id: string, viewer: { id: number; username: string }, signal: AbortSignal): Promise<Conversation | null> => {
    const pages: PeopleMessage[][] = [];
    const thread = await visitPeopleSnapshot(
        api,
        id,
        signal,
        async (messages) => {
            pages.push(messages);
            return true;
        },
        true
    );
    const peopleSnapshot = snapshotVersion(thread);
    const peer = thread.username ?? i18n.t('chat.people.deletedAccount');
    const messages = pages
        .reverse()
        .flat()
        .map((message) => {
            const own = message.authorId === viewer.id;
            if (!own && message.authorId !== thread.peerId) throw new Error('Invalid private export author.');
            return { id: message.id, role: 'user', content: message.deleted === null ? message.body : i18n.t('chat.people.deletedMessage'), timestamp: message.created, messagingSenderDisplayName: own ? viewer.username : peer, messagingSenderId: String(message.authorId), participant: { own, deletedAt: message.deleted, files: message.files } } satisfies Conversation['messages'][number];
        });
    const first = messages[0];
    const last = messages.at(-1);
    if (!first || !last) return null;
    return { id, peopleSnapshot, title: thread.title ?? peer, createdAt: first.timestamp, updatedAt: last.timestamp, modelSettings: { model: null }, isFavorite: thread.favorite, color: thread.color, messages };
};

export { readPeopleExport, visitPeopleSnapshot };
export type { PeopleReader };
