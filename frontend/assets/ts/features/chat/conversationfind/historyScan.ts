/* SoAI - Bounded operation-local conversation find history scanning [frontend/assets/ts/features/chat/conversationfind/historyScan.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { scanLiteralOccurrences, type LiteralSearchQuery } from '@core/search/literalOccurrences.ts';
import { SearchWorkBudget } from '@core/search/searchWorkBudget.ts';
import { createConversationFindEntry } from '@features/chat/message/messageRenderSignature.ts';
import type { ConversationFindEntry } from '@features/chat/conversationfind/contracts.ts';
import { resolveConversationFindMessages } from '@features/chat/conversationfind/searchMessages.ts';
import { CONVERSATION_FIND_MESSAGE_LIMIT, ConversationFindResultIndex } from '@features/chat/conversationfind/searchResults.ts';
import { resolvePersistedMessageCursor } from '@features/chat/message/persistedMessageIdentity.ts';
import type { MessageSearchTextProjection } from '@features/chat/message/searchTextProjection.ts';
import { visitPeopleSnapshot, type PeopleReader } from '@features/chat/storage/peopleSnapshot.ts';
import { visitConversationSnapshot, type ConversationSnapshotMetadata, type ConversationSnapshotReader } from '@features/chat/storage/conversationSnapshotLoading.ts';
import type { MessageCursor } from '@features/chat/storage/storageModels.ts';

const peopleFindEntry = (message: import('@core/api/contracts/peopleChat.ts').PeopleMessage, count: number): ConversationFindEntry => ({ messageId: message.id, semanticId: message.id, cursor: null, orderCursor: null, orderTimestamp: message.position, sourceRevision: String(message.revision), comparison: null, count });
interface ConversationFindScanResult extends ConversationSnapshotMetadata {
    index: ConversationFindResultIndex;
    truncated: boolean;
    oldestScannedCursor: MessageCursor | null;
}

interface ConversationFindScanOptions {
    conversationId: string;
    query: LiteralSearchQuery;
    documentRef: Document;
    projection: MessageSearchTextProjection;
    signal: AbortSignal;
}

const scanConversationFindHistory = async (manager: ConversationSnapshotReader | PeopleReader, options: Omit<ConversationFindScanOptions, 'projection'> & Partial<Pick<ConversationFindScanOptions, 'projection'>>): Promise<ConversationFindScanResult> => {
    if (!options.query.foldedText) throw new Error('Conversation search requires a nonempty query');
    const budget = new SearchWorkBudget(options.documentRef.defaultView, options.signal);
    const projectMessageText = options.projection;
    const matches: ConversationFindEntry[] = [];
    let truncated = false;
    if ('messages' in manager) {
        const { conversationId, signal } = options;
        let visitedCount = 0;
        let remaining = 8 * 1024 * 1024;
        const { tail, clearedThrough, revision } = await visitPeopleSnapshot(manager, conversationId, signal, async (messages) => {
            await budget.checkpoint(true);
            for (const message of messages.toReversed()) {
                remaining -= message.body.length;
                if (remaining < 0 || visitedCount >= CONVERSATION_FIND_MESSAGE_LIMIT) {
                    truncated = true;
                    break;
                }
                visitedCount++;
                if (message.deleted) continue;
                const { count } = await scanLiteralOccurrences(message.body, options.query, budget);
                if (count) matches.push(peopleFindEntry(message, count));
            }
            return !truncated;
        });
        return { totalCount: tail - clearedThrough, revision, visitedCount, index: new ConversationFindResultIndex(matches), truncated, oldestScannedCursor: null };
    }
    if (!projectMessageText) throw new Error('Missing model search projection');
    let oldestScannedCursor: MessageCursor | null = null;
    const metadata = await visitConversationSnapshot(manager, options.conversationId, {
        pageLimit: 25,
        signal: options.signal,
        verifyFreshness: true,
        visitPage: async (messages) => {
            await budget.checkpoint(true);
            const orderedMessages = resolveConversationFindMessages(messages);
            for (let index = orderedMessages.length - 1; index >= 0; index -= 1) {
                const candidate = orderedMessages[index];
                if (!candidate) continue;
                await budget.checkpoint();
                let count = 0;
                await projectMessageText(candidate.message, budget, async (block) => {
                    const result = await scanLiteralOccurrences(block.text, options.query, budget);
                    count += result.count;
                    return true;
                });
                oldestScannedCursor = resolvePersistedMessageCursor(candidate.message);
                if (count === 0) continue;
                if (matches.length === CONVERSATION_FIND_MESSAGE_LIMIT) {
                    truncated = true;
                    return false;
                }
                matches.push(createConversationFindEntry(candidate.message, count, candidate.orderMessage));
            }
            return true;
        }
    });
    return { totalCount: metadata.totalCount, revision: metadata.revision, visitedCount: metadata.visitedCount, index: new ConversationFindResultIndex(matches), truncated, oldestScannedCursor };
};

export { peopleFindEntry, scanConversationFindHistory };
export type { ConversationFindScanOptions, ConversationFindScanResult };
