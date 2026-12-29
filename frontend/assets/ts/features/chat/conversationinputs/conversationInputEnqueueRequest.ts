/* SoAI - Durable conversation input enqueue request construction [frontend/assets/ts/features/chat/conversationinputs/conversationInputEnqueueRequest.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import type { ConversationInputAdmission, ConversationInputEnqueueRequest } from '@core/api/contracts/chatQueueDraftContracts.ts';
import type { WebuiInputQueueEndpoints } from '@core/api/endpoints/webuiChatInputQueueEndpoints.ts';
import { APIError } from '@core/apiError.ts';
import { stableJsonStringify } from '@core/serialization/json.ts';
import { isAmbiguousAdmissionError, recoverAmbiguousRegenerationAdmission } from '@features/chat/conversationinputs/regenerationAdmissionRecovery.ts';
import { ensureError } from '@core/errors/coerce.ts';
import { toTrimmedString } from '@core/normalize.ts';
import { throwIfAborted } from '@core/errors/abort.ts';
import { sha256Hex } from '@core/security/sha256.ts';
import { generateSecureId } from '@core/primitives/idGenerator.ts';
import { containsSoaiPathToken } from '@core/soailinks/codec.ts';
import { isJsonObject, type JsonObject } from '@core/types/jsonValues.ts';
import type { ChatContentSegment } from '@features/chat/ChatTypes.ts';
import type { ComposerDraftSubmission } from '@features/chat/composerdraft/composerDraftTypes.ts';
import { clearUnresolvedAdmission, persistUnresolvedAdmission, readUnresolvedAdmission } from '@features/chat/conversationinputs/conversationInputAdmissionStorage.ts';
import { serializeStorageContentPart } from '@features/chat/storage/messageNormalization.ts';

interface ConversationInputEnqueuePayload {
    intent: 'queued' | 'steer';
    text: string | null;
    sourceText: string | null;
    attachmentContent: readonly ChatContentSegment[];
    steeringTargetRequestId?: string;
    retainUntilDraftSettlement?: boolean;
    draftSubmission?: ComposerDraftSubmission;
}

const buildConversationInputEnqueueRequest = (payload: ConversationInputEnqueuePayload, clientId: string): ConversationInputEnqueueRequest => {
    const text = toTrimmedString(payload.text) || null;
    const promptHistoryText = toTrimmedString(payload.sourceText) || null;
    const attachmentContent: JsonObject[] = [];
    for (const entry of payload.attachmentContent) {
        const serialized = serializeStorageContentPart(entry);
        if (!isJsonObject(serialized)) {
            throw new Error('Conversation input attachment_content entries must serialize to objects.');
        }
        attachmentContent.push(serialized);
    }
    if (text === null && attachmentContent.length === 0) {
        throw new Error('Conversation input enqueue requires text or attachment_content.');
    }
    if (text !== null && promptHistoryText === null) throw new Error('Conversation input source text must accompany textual input.');
    if (text === null && promptHistoryText !== null && !containsSoaiPathToken(promptHistoryText)) throw new Error('Attachment-only conversation input cannot include source text.');
    const isSteer = payload.intent === 'steer';
    return {
        inputType: isSteer ? 'steer' : 'prompt',
        text,
        promptHistoryText,
        attachmentContent,
        clientId,
        clientRequestId: generateSecureId({ prefix: 'cinput_req', separator: '_' }),
        fallbackToPrompt: isSteer,
        ...(isSteer && payload.steeringTargetRequestId !== undefined ? { steeringTargetRequestId: payload.steeringTargetRequestId } : {})
    };
};

type EnqueueAdmission = { receipt: ConversationInputAdmission; feedback: JsonObject | undefined; settleDraft: () => void };
type EnqueueApi = Pick<WebuiInputQueueEndpoints, 'enqueue' | 'readAdmission'>;

class ConversationInputEnqueueRequests {
    readonly #inFlight = new Map<string, Promise<EnqueueAdmission>>();

    async admit(conversationId: string, draft: ConversationInputEnqueueRequest, api: EnqueueApi, signal: AbortSignal, submission?: ComposerDraftSubmission): Promise<EnqueueAdmission & { feedbackMatches: boolean }> {
        throwIfAborted(signal);
        const persistedDraft = submission !== undefined && 'revision' in submission;
        const submissionId = persistedDraft ? `draft:${submission.revision}` : `local:${submission?.localId ?? draft.clientRequestId}`;
        const key = `soai.chat.unresolved-input.v2:${draft.clientId}:${conversationId}:${submissionId}`;
        let admission = this.#inFlight.get(key);
        if (admission === undefined) {
            admission = this.#submit(conversationId, submission === undefined ? null : key, persistedDraft && submission.recoverLegacy === true, draft, api, signal).finally(() => {
                this.#inFlight.delete(key);
            });
            this.#inFlight.set(key, admission);
        }
        const result = await admission;
        return { ...result, feedbackMatches: stableJsonStringify(result.feedback ?? null) === stableJsonStringify(draft.contentPreviewFeedback ?? null) };
    }

    async #submit(conversationId: string, key: string | null, recoverLegacy: boolean, draft: ConversationInputEnqueueRequest, api: EnqueueApi, signal: AbortSignal): Promise<EnqueueAdmission> {
        const previous = key === null ? null : (readUnresolvedAdmission(key) ?? (recoverLegacy ? this.#migrateLegacy(conversationId, key, draft) : null));
        const request = previous === null ? draft : { ...draft, clientRequestId: previous };
        const settleDraft = (): void => {
            if (key !== null) clearUnresolvedAdmission(key, request.clientRequestId);
        };
        const readReceipt = async (): Promise<ConversationInputAdmission | null> => {
            try {
                return await api.readAdmission(conversationId, request.clientId, request.clientRequestId, signal);
            } catch (error) {
                const failure = ensureError(error);
                if (failure instanceof APIError && failure.status === 409) settleDraft();
                throw failure;
            }
        };
        if (previous !== null) {
            const receipt = await readReceipt();
            if (receipt !== null) return { receipt, feedback: receipt.acceptedPreviewFeedback, settleDraft };
        }
        throwIfAborted(signal);
        if (previous === null && key !== null) persistUnresolvedAdmission(key, request.clientRequestId);
        let postAcknowledged = false;
        try {
            const receipt = await recoverAmbiguousRegenerationAdmission({
                signal,
                admit: async () => {
                    const accepted = await api.enqueue(conversationId, request);
                    postAcknowledged = true;
                    return accepted;
                },
                readReceipt: async () => {
                    const accepted = await readReceipt();
                    if (accepted === null) throw new APIError(404, 'Chat input admission receipt is not available.');
                    return accepted;
                }
            });
            return { receipt, feedback: postAcknowledged ? request.contentPreviewFeedback : receipt.acceptedPreviewFeedback, settleDraft };
        } catch (error) {
            const failure = ensureError(error);
            if (failure instanceof APIError && failure.status >= 400 && failure.status < 500 && failure.status !== 408 && !isAmbiguousAdmissionError(failure)) {
                if (previous === null) settleDraft();
                else if (failure.status === 409) {
                    const receipt = await readReceipt();
                    if (receipt !== null) return { receipt, feedback: receipt.acceptedPreviewFeedback, settleDraft };
                }
            }
            throw failure;
        }
    }

    #migrateLegacy(conversationId: string, key: string, draft: ConversationInputEnqueueRequest): string | null {
        const content = stableJsonStringify({ text: draft.text, promptHistoryText: draft.promptHistoryText, attachmentContent: draft.attachmentContent });
        const legacyKey = `soai.chat.unresolved-input.v1:${draft.clientId}:${conversationId}:${sha256Hex(content)}`;
        const previous = readUnresolvedAdmission(legacyKey);
        if (previous !== null) {
            persistUnresolvedAdmission(key, previous);
            clearUnresolvedAdmission(legacyKey, previous);
        }
        return previous;
    }
}

export { buildConversationInputEnqueueRequest, ConversationInputEnqueueRequests };
export type { ConversationInputEnqueuePayload };
