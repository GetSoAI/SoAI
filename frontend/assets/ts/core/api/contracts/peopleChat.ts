/* SoAI - People response validation [frontend/assets/ts/core/api/contracts/peopleChat.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import type { ApiQueryParameters } from '@core/api/types/request.ts';
import type { ApiResponsePayload } from '@core/api/types/payload.ts';
import { isCanonicalUsernameInput } from '@core/users/username.ts';
import { parseConversationId } from '@core/chat/conversationIdentifier.ts';
import { MAX_CHAT_COMPOSER_TEXT_LENGTH } from '@core/chat/protocols.ts';
import { unicodeCodePointLength } from '@core/primitives/text.ts';
import { readRequiredPositiveSafeIntegerValue } from '@core/types/payloadNumberReaders.ts';
import { readRequiredStringArrayValue } from '@core/types/payloadArrayReaders.ts';
import { assertExactRecordKeys, readRequiredJsonObjectArrayValue, requireRecord } from '@core/types/payloadRecordReaders.ts';
import { readRequiredBooleanValue, readRequiredNonEmptyStringValue, readRequiredStringValue, readRequiredEpochMsValue } from '@core/types/payloadValueReaders.ts';
import type { JsonObject, JsonValue } from '@core/types/jsonValues.ts';

export const PEOPLE_FILE_LIMIT = 16;
const PEOPLE_PAGE_SIZE = 40;

const counter = (value: JsonValue | undefined, field: string): number => (value === 0 ? 0 : readRequiredPositiveSafeIntegerValue(value, field));
const bootIdentity = (record: JsonObject): string => readRequiredNonEmptyStringValue(record['boot_id'], 'boot_id');
const username = (value: JsonValue | undefined): string => {
    const name = readRequiredNonEmptyStringValue(value, 'username');
    if (!isCanonicalUsernameInput(name) || name !== name.toLowerCase()) throw new TypeError('Invalid People username.');
    return name;
};

const decodeDirectory = (payload: ApiResponsePayload) => {
    const record = requireRecord(payload, 'People directory');
    assertExactRecordKeys(record, ['boot_id', 'revision', 'people', 'after'], 'People directory');
    const people = readRequiredJsonObjectArrayValue(record['people'], 'people').map((entry) => {
        assertExactRecordKeys(entry, ['id', 'username'], 'Person');
        return { id: readRequiredPositiveSafeIntegerValue(entry['id'], 'id'), username: username(entry['username']) };
    });
    const after = record['after'] === null ? null : username(record['after']);
    if (people.some((person, index) => person.username <= (people[index - 1]?.username ?? '')) || people.length > PEOPLE_PAGE_SIZE || (after !== null && people.at(-1)?.username !== after) || new Set(people.map((person) => person.id)).size !== people.length) throw new TypeError('Invalid directory page.');
    return { bootId: bootIdentity(record), revision: counter(record['revision'], 'revision'), people, after };
};

const threadId = (record: JsonObject): string => {
    const id = readRequiredNonEmptyStringValue(record['thread_id'], 'thread_id');
    if (parseConversationId(id) !== id) throw new TypeError('Invalid People thread.');
    return id;
};

const decodePeopleFences = (payload: JsonValue) => {
    const record = requireRecord(payload, 'People snapshot');
    assertExactRecordKeys(record, ['boot_id', 'catalog_revision', 'directory_revision', 'notifications', 'thread'], 'People snapshot');
    const thread = record['thread'] === null ? null : requireRecord(record['thread'], 'Thread fence');
    if (thread) assertExactRecordKeys(thread, ['thread_id', 'revision', 'archive_revision', 'read_position', 'draft_revision'], 'Thread fence');
    return { bootId: bootIdentity(record), directory: counter(record['directory_revision'], 'directory_revision'), catalog: counter(record['catalog_revision'], 'catalog_revision'), notifications: readRequiredBooleanValue(record['notifications'], 'notifications'), thread: thread ? { id: threadId(thread), revision: counter(thread['revision'], 'revision'), archive: counter(thread['archive_revision'], 'archive_revision'), read: counter(thread['read_position'], 'read_position'), draft: counter(thread['draft_revision'], 'draft_revision') } : null };
};
export type PeopleFences = ReturnType<typeof decodePeopleFences>;
export { decodePeopleFences };

const decodeOpenedThread = (payload: ApiResponsePayload, bootId: string): string => {
    const record = requireRecord(payload, 'Opened thread');
    assertExactRecordKeys(record, ['thread_id', 'boot_id'], 'Opened thread');
    if (bootIdentity(record) !== bootId) throw new TypeError('People session changed.');
    return threadId(record);
};

const decodeMember = (record: JsonObject, detail = false) => {
    const keys = ['thread_id', 'list_order', 'cleared_through', 'title', 'favorite', 'color', 'archived', 'archive_revision', 'read_position', 'peer_id', 'username', 'revision', 'tail', 'unread', 'writable'];
    if (detail) keys.push('boot_id', 'directory_revision', 'peer_avatar');
    assertExactRecordKeys(record, keys, 'Private conversation');
    const tail = counter(record['tail'], 'tail');
    const revision = counter(record['revision'], 'revision');
    const readPosition = counter(record['read_position'], 'read_position');
    const clearedThrough = counter(record['cleared_through'], 'cleared_through');
    const color = record['color'];
    if (color !== null && color !== 'red' && color !== 'yellow' && color !== 'green' && color !== 'purple' && color !== 'blue') throw new TypeError('Invalid conversation color.');
    if (tail > revision || readPosition > tail || clearedThrough > readPosition) throw new TypeError('Invalid thread position.');
    return {
        id: threadId(record),
        tail,
        revision,
        readPosition,
        clearedThrough,
        color,
        title: record['title'] === null ? null : readRequiredNonEmptyStringValue(record['title'], 'title'),
        favorite: readRequiredBooleanValue(record['favorite'], 'favorite'),
        peerId: readRequiredPositiveSafeIntegerValue(record['peer_id'], 'peer_id'),
        username: record['username'] === null ? null : username(record['username']),
        writable: readRequiredBooleanValue(record['writable'], 'writable'),
        archived: readRequiredBooleanValue(record['archived'], 'archived'),
        archiveRevision: counter(record['archive_revision'], 'archive_revision'),
        unread: readRequiredBooleanValue(record['unread'], 'unread'),
        order: readRequiredPositiveSafeIntegerValue(record['list_order'], 'list_order')
    };
};

const decodeCatalog = (payload: ApiResponsePayload) => {
    const record = requireRecord(payload, 'People catalog');
    assertExactRecordKeys(record, ['boot_id', 'directory_revision', 'revision', 'threads', 'before'], 'Private conversations');
    const revision = counter(record['revision'], 'revision');
    const threads = readRequiredJsonObjectArrayValue(record['threads'], 'threads').map((entry) => decodeMember(entry));
    const before = record['before'] === null ? null : readRequiredPositiveSafeIntegerValue(record['before'], 'before');
    if (threads.length > PEOPLE_PAGE_SIZE || threads.some((thread, index) => thread.order > revision || (index > 0 && thread.order >= (threads[index - 1]?.order ?? 0))) || new Set(threads.map((thread) => thread.id)).size !== threads.length || (before !== null && before !== threads.at(-1)?.order)) throw new TypeError('Invalid private catalog order.');
    return { bootId: bootIdentity(record), directoryRevision: counter(record['directory_revision'], 'directory_revision'), revision, threads, before };
};

const decodeThread = (payload: ApiResponsePayload, expected: string) => {
    const record = requireRecord(payload, 'People thread');
    const thread = decodeMember(record, true);
    if (thread.id !== expected) throw new TypeError('Incorrect People thread.');
    const peerAvatar = record['peer_avatar'];
    if (peerAvatar !== null && (typeof peerAvatar !== 'string' || peerAvatar.length > 131072 || !/^data:image\/png;base64,iVBORw0KGgo[A-Za-z0-9+/]+={0,2}$/.test(peerAvatar))) throw new TypeError('Invalid People avatar.');
    return { ...thread, peerAvatar, bootId: bootIdentity(record), directoryRevision: counter(record['directory_revision'], 'directory_revision') };
};

const decodeFile = (entry: JsonObject) => {
    const id = readRequiredNonEmptyStringValue(entry['attachment_id'], 'attachment_id');
    if (!/^[a-f0-9]{32}$/.test(id)) throw new TypeError('Invalid People attachment.');
    if ('available' in entry) {
        assertExactRecordKeys(entry, ['attachment_id', 'display_name', 'size_bytes', 'expires_at_ms', 'available'], 'Private draft file');
        if (entry['available'] !== 0 && entry['available'] !== 1) throw new TypeError('Invalid attachment availability.');
    } else if (!('state' in entry)) assertExactRecordKeys(entry, ['attachment_id', 'display_name', 'size_bytes'], 'Private message file');
    const available = entry['available'] !== 0 && entry['display_name'] !== null;
    const expires = 'expires_at_ms' in entry ? readRequiredEpochMsValue(entry['expires_at_ms'], 'expires_at_ms') : null;
    return { id, expires, name: available ? readRequiredNonEmptyStringValue(entry['display_name'], 'display_name') : null, size: available ? counter(entry['size_bytes'], 'size_bytes') : null };
};

export class UnavailablePeopleUpload extends TypeError {}

const decodeUpload = (payload: ApiResponsePayload, expected: string, bootId: string) => {
    const record = requireRecord(payload, 'People upload');
    assertExactRecordKeys(record, ['thread_id', 'boot_id', 'attachment_id', 'display_name', 'size_bytes', 'expires_at_ms', 'state'], 'Private upload');
    if (threadId(record) !== expected || bootIdentity(record) !== bootId) throw new TypeError('Unexpected upload scope.');
    if (record['state'] === 'claimed' || record['state'] === 'revoked' || record['state'] === 'purged') throw new UnavailablePeopleUpload('Upload is unavailable.');
    if (record['state'] !== 'ready') throw new TypeError('Unexpected upload state.');
    const file = decodeFile(record);
    if (file.name === null) throw new TypeError('Missing upload metadata.');
    return file;
};

const content = (record: JsonObject) => {
    const body = readRequiredStringValue(record['body'], 'body');
    if (unicodeCodePointLength(body) > MAX_CHAT_COMPOSER_TEXT_LENGTH) throw new TypeError('Oversized message.');
    const files = readRequiredJsonObjectArrayValue(record['files'], 'files').map(decodeFile);
    if (files.length > PEOPLE_FILE_LIMIT || new Set(files.map((file) => file.id)).size !== files.length) throw new TypeError('Invalid People files.');
    return { body, files, revision: counter(record['revision'], 'revision') };
};

const decodeDraft = (payload: ApiResponsePayload) => {
    const record = requireRecord(payload, 'People draft');
    assertExactRecordKeys(record, ['body', 'files', 'revision', 'boot_id', 'staged_ids'], 'Private draft');
    const stagedIds = readRequiredStringArrayValue(record['staged_ids'], 'staged_ids');
    if (stagedIds.length > PEOPLE_FILE_LIMIT * 2 || stagedIds.some((id, index) => !/^[a-f0-9]{32}$/.test(id) || id <= (stagedIds[index - 1] ?? ''))) throw new TypeError('Invalid staged attachment identities.');
    return { ...content(record), stagedIds, bootId: bootIdentity(record) };
};

const decodeMessages = (payload: ApiResponsePayload, expected: string, query: ApiQueryParameters = { mode: 'receipt' }) => {
    const record = requireRecord(payload, 'People transcript');
    assertExactRecordKeys(record, ['thread', 'messages', 'cursor', 'complete'], 'Private transcript');
    const thread = decodeThread(record['thread'], expected);
    const messages = readRequiredJsonObjectArrayValue(record['messages'], 'messages').map((entry) => {
        assertExactRecordKeys(entry, ['message_id', 'author_id', 'position', 'revision', 'body', 'files', 'created_at_ms', 'deleted_at_ms'], 'Private message');
        const message = content(entry);
        const id = readRequiredNonEmptyStringValue(entry['message_id'], 'message_id');
        if (!/^[a-f0-9]{32}$/.test(id) || message.files.some((file) => file.name === null)) throw new TypeError('Invalid private message identity.');
        const position = readRequiredPositiveSafeIntegerValue(entry['position'], 'position');
        const deleted = entry['deleted_at_ms'] === null ? null : readRequiredEpochMsValue(entry['deleted_at_ms'], 'deleted_at_ms');
        if (position <= thread.clearedThrough || position > thread.tail || message.revision < position || message.revision > thread.revision || (deleted !== null && (message.body || message.files.length))) throw new TypeError('Invalid People message.');
        return { ...message, position, deleted, id, authorId: readRequiredPositiveSafeIntegerValue(entry['author_id'], 'author_id'), created: readRequiredEpochMsValue(entry['created_at_ms'], 'created_at_ms') };
    });
    const complete = readRequiredBooleanValue(record['complete'], 'complete');
    const cursor = record['cursor'] === null ? null : readRequiredPositiveSafeIntegerValue(record['cursor'], 'cursor');
    if (messages.length > PEOPLE_PAGE_SIZE || (cursor === null) !== (messages.length === 0) || (!complete && cursor === null) || new Set(messages.map((message) => message.id)).size !== messages.length) throw new TypeError('Invalid transcript page.');
    const mode = query['mode'];
    const anchor = query['anchor'];
    if (new Set(messages.map((message) => message.position)).size !== messages.length || new Set(messages.map((message) => message.revision)).size !== messages.length) throw new TypeError('Duplicate private message position or revision.');
    if (mode === 'receipt') {
        if (!complete || messages.length > 1 || cursor !== (messages[0]?.position ?? null)) throw new TypeError('Invalid private receipt.');
    } else if (mode !== 'changes') {
        const reverse = mode === 'tail' || mode === 'before';
        const start = mode === 'tail' ? thread.tail : typeof anchor === 'number' ? anchor + (mode === 'after' ? 1 : mode === 'before' ? -1 : 0) : 0;
        const ordered = reverse ? messages.toReversed() : messages;
        const expectedCount = reverse ? start - thread.clearedThrough : thread.tail - start + 1;
        if (expectedCount < messages.length || complete !== (expectedCount === messages.length) || cursor !== (ordered.at(-1)?.position ?? null) || ordered.some((message, index) => message.position !== start + (reverse ? -index : index))) throw new TypeError('Inconsistent private window.');
    }
    return { thread, messages, cursor, complete };
};

const decodeRevision = (payload: ApiResponsePayload): number => {
    const record = requireRecord(payload, 'People revision');
    assertExactRecordKeys(record, ['revision'], 'Private revision');
    return counter(record['revision'], 'revision');
};
const decodeRead = (payload: ApiResponsePayload) => {
    const record = requireRecord(payload, 'Read state');
    assertExactRecordKeys(record, ['read_position', 'unread'], 'Private read state');
    return { position: counter(record['read_position'], 'read_position'), unread: readRequiredBooleanValue(record['unread'], 'unread') };
};

type PeopleThread = ReturnType<typeof decodeThread>;
type PeopleMessage = ReturnType<typeof decodeMessages>['messages'][number];
export type { PeopleThread, PeopleMessage };
export { decodeUpload, decodeDirectory, decodeOpenedThread, decodeCatalog, decodeThread, decodeDraft, decodeMessages, decodeRevision, decodeRead };

type PeopleContinuation = { viewerId: number; revision: number; bootId: string };
type DirectoryRequest = { prefix: string } & ({ after?: never } | (PeopleContinuation & { after: string }));
type CatalogRequest = { archived: boolean } & ({ before?: never } | (PeopleContinuation & { before: number; directoryRevision: number }));

const serializePeopleRuntime = (bootId: string) => ({ 'boot_id': bootId });
const serializeContinuation = (page: PeopleContinuation) => ({ ...serializePeopleRuntime(page.bootId), 'viewer_id': page.viewerId, revision: page.revision });
const serializeDirectoryQuery = (query: DirectoryRequest): ApiQueryParameters => (query.after === undefined ? { prefix: query.prefix } : { ...serializeContinuation(query), prefix: query.prefix, 'original_prefix': query.prefix, after: query.after });
const serializeCatalogQuery = (query: CatalogRequest): ApiQueryParameters => (query.before === undefined ? { archived: query.archived } : { ...serializeContinuation(query), archived: query.archived, 'original_archived': query.archived, 'directory_revision': query.directoryRevision, before: query.before });
const serializePeopleRevision = (bootId: string, revision: number) => ({ ...serializePeopleRuntime(bootId), revision });
const serializePeopleSend = (bootId: string, requestId: string, revision: number): JsonObject => ({ ...serializePeopleRuntime(bootId), 'request_id': requestId, 'draft_revision': revision });
export { serializePeopleRuntime, serializePeopleRevision, serializePeopleSend, serializeCatalogQuery, serializeDirectoryQuery };
export type { DirectoryRequest, CatalogRequest };
