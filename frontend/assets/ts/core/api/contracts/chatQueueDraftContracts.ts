/* SoAI - Frontend chat queue and draft boundary contracts [frontend/assets/ts/core/api/contracts/chatQueueDraftContracts.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import type { ApiResponsePayload } from '@core/api/types/payload.ts';
import { CONVERSATION_INPUT_ACTIVE_STATES, CONVERSATION_INPUT_LIFECYCLE_STATES, MAX_CHAT_COMPOSER_TEXT_LENGTH, type ConversationInputActiveState, type ConversationInputLifecycleState } from '@core/chat/protocols.ts';
import { unicodeCodePointLength } from '@core/primitives/text.ts';
import { decodeWebuiMessageContentPart, type WebuiMessageContentPart } from '@core/api/contracts/webuiMessageContentPartContract.ts';
import { readRequiredNonNegativeIntegerValue, readRequiredPositiveIntegerValue } from '@core/types/payloadNumberReaders.ts';
import { readNullableJsonObjectValue, readRequiredJsonObjectArrayValue, requireRecord } from '@core/types/payloadRecordReaders.ts';
import { readRequiredBooleanValue, readRequiredEnumValue, readRequiredNonEmptyStringValue, readRequiredStringValue } from '@core/types/payloadValueReaders.ts';
import type { JsonObject, JsonValue } from '@core/types/jsonValues.ts';

type ConversationInputType = 'prompt' | 'steer' | 'control';

interface ConversationInputRecord<TState extends ConversationInputLifecycleState> {
    inputId: string;
    inputType: ConversationInputType;
    text: string;
    attachmentContent: WebuiMessageContentPart[];
    pendingMediaCount?: number;
    materializedMessageId?: number | null;
    acceptedAtMs: number;
    state: TState;
    isRegeneration: boolean;
    isHeld: boolean;
}

type ConversationInput = ConversationInputRecord<ConversationInputActiveState>;

interface ConversationInputAdmission extends ConversationInputRecord<ConversationInputLifecycleState> {
    isDispatchableHead: boolean;
    acceptedPreviewFeedback?: JsonObject;
}

interface ConversationInputFailure {
    inputId: string;
    state: 'failed' | 'effect_unknown';
    terminalAtMs: number;
    materializedMessageId?: number | null;
    rejectedParameter?: string;
}

interface ConversationInputFailureCursor {
    beforeTerminalAtMs: number;
    beforeInputId: string;
}

interface ConversationInputListResponse {
    items: ConversationInput[];
    headInputId?: string | null;
    failures?: ConversationInputFailure[];
    nextFailureCursor?: ConversationInputFailureCursor | null;
}

interface ConversationInputEnqueueRequest {
    inputType: 'prompt' | 'steer';
    text: string | null;
    promptHistoryText: string | null;
    attachmentContent: JsonObject[];
    clientId: string;
    clientRequestId: string;
    fallbackToPrompt: boolean;
    steeringTargetRequestId?: string;
    contentPreviewFeedback?: JsonObject;
}

interface ConversationDraft {
    convId: string;
    userId: number;
    text: string;
    sourceText: string;
    attachmentContent: JsonValue[];
    attachments: JsonObject[];
    droppedAttachmentCount: number;
    createdAtMs: number;
    updatedAtMs: number;
    clientId: string;
}

interface ConversationDraftResponse {
    draft: ConversationDraft | null;
    revision: number;
}

interface ConversationDraftSaveRequest {
    text: string | null;
    sourceText: string;
    attachmentContent: JsonValue[];
    clientId: string;
    clientSequence: number;
    baseRevision: number;
}

const decodeAttachmentContent = (value: JsonValue | undefined, label: string): WebuiMessageContentPart[] => {
    const entries = readRequiredJsonObjectArrayValue(value, label);
    return entries.map((entry, index) => decodeWebuiMessageContentPart(entry, `${label}[${String(index)}]`));
};

const decodeConversationInputRecord = <TState extends ConversationInputLifecycleState>(value: JsonValue, label: string, states: readonly TState[]): ConversationInputRecord<TState> => {
    const record = requireRecord(value, label);
    const text = readRequiredStringValue(record['text'], `${label}.text`);
    const attachmentContent = decodeAttachmentContent(record['attachment_content'], `${label}.attachment_content`);
    const isRegeneration = readNullableJsonObjectValue(record['regeneration_request'], `${label}.regeneration_request`) !== null;
    const media = record['media_descriptors'];
    const materializedMessageId = record['materialized_message_id'];
    const pendingMediaCount = media === undefined || attachmentContent.length > 0 ? 0 : readRequiredJsonObjectArrayValue(media, `${label}.media_descriptors`).length;
    if (!text.trim() && attachmentContent.length === 0 && pendingMediaCount === 0 && !isRegeneration) throw new TypeError(`${label} must include text, attachment_content, or media_descriptors.`);
    return {
        inputId: readRequiredNonEmptyStringValue(record['input_id'], `${label}.input_id`).trim(),
        inputType: readRequiredEnumValue(record['input_type'], `${label}.input_type`, ['prompt', 'steer', 'control']),
        text: text.trim(),
        attachmentContent: attachmentContent,
        ...(pendingMediaCount > 0 ? { pendingMediaCount } : {}),
        ...(materializedMessageId === undefined ? {} : { materializedMessageId: materializedMessageId === null ? null : readRequiredPositiveIntegerValue(materializedMessageId, `${label}.materialized_message_id`) }),
        acceptedAtMs: readRequiredPositiveIntegerValue(record['accepted_at_ms'], `${label}.accepted_at_ms`),
        state: readRequiredEnumValue(record['state'], `${label}.state`, states),
        isRegeneration,
        isHeld: readRequiredBooleanValue(record['is_held'], `${label}.is_held`)
    };
};

const decodeConversationInputList = (value: ApiResponsePayload): ConversationInputListResponse => {
    const record = requireRecord(value, 'Conversation inputs list response');
    const items = readRequiredJsonObjectArrayValue(record['items'], 'Conversation inputs list response.items').map((item, index) => decodeConversationInputRecord(item, `Conversation input response[${String(index)}]`, CONVERSATION_INPUT_ACTIVE_STATES));
    const head = record['head_input_id'];
    const headInputId = head === undefined || head === null ? head : readRequiredNonEmptyStringValue(head, 'Conversation input queue head');
    if (headInputId && !items.some((item) => item.inputId === headInputId && !item.isHeld)) throw new TypeError('Conversation input queue head must reference an unheld item.');
    const queue = { items, ...(headInputId === undefined ? {} : { headInputId }) };
    if (record['failures'] === undefined) return queue;
    const failures = readRequiredJsonObjectArrayValue(record['failures'], 'Conversation input failures').map((failure): ConversationInputFailure => ({
        inputId: readRequiredNonEmptyStringValue(failure['input_id'], 'Failed input identity'),
        state: readRequiredEnumValue(failure['state'], 'Failed input state', ['failed', 'effect_unknown']),
        terminalAtMs: readRequiredPositiveIntegerValue(failure['terminal_at_ms'], 'Failed input terminal time'),
        ...(failure['materialized_message_id'] === undefined ? {} : { materializedMessageId: failure['materialized_message_id'] === null ? null : readRequiredPositiveIntegerValue(failure['materialized_message_id'], 'Failed input message identity') }),
        ...(failure['rejected_parameter'] === undefined || failure['rejected_parameter'] === null ? {} : { rejectedParameter: readRequiredNonEmptyStringValue(failure['rejected_parameter'], 'Rejected input parameter') })
    }));
    const cursor = record['next_failure_cursor'];
    if (cursor === null) return { ...queue, failures, nextFailureCursor: null };
    const cursorRecord = requireRecord(cursor, 'Conversation input failure cursor');
    return {
        ...queue,
        failures,
        nextFailureCursor: {
            beforeTerminalAtMs: readRequiredPositiveIntegerValue(cursorRecord['before_terminal_at_ms'], 'Failure cursor time'),
            beforeInputId: readRequiredNonEmptyStringValue(cursorRecord['before_input_id'], 'Failure cursor identity')
        }
    };
};

const decodeConversationInputCreated = (value: ApiResponsePayload): ConversationInputAdmission => {
    const record = requireRecord(value, 'Conversation input create response');
    const metadata = readNullableJsonObjectValue(record['source_metadata'], 'Conversation input metadata');
    const feedback = readNullableJsonObjectValue(metadata?.['content_preview_feedback'], 'Conversation input accepted preview feedback');
    return {
        ...decodeConversationInputRecord(record, 'Conversation input create response', CONVERSATION_INPUT_LIFECYCLE_STATES),
        ...(feedback === null ? {} : { acceptedPreviewFeedback: feedback }),
        isDispatchableHead: readRequiredBooleanValue(record['is_dispatchable_head'], 'Conversation input create response.is_dispatchable_head')
    };
};

const decodeConversationInputReceipt = (value: ApiResponsePayload): ConversationInputAdmission | null => {
    const record = requireRecord(value, 'Conversation input receipt response');
    return record['receipt'] === null ? null : decodeConversationInputCreated(record['receipt']);
};

const decodeConversationDraft = (value: JsonValue): ConversationDraft => {
    const label = 'Conversation draft response.draft';
    const record = requireRecord(value, label);
    const attachmentContent = record['attachment_content'];
    if (!Array.isArray(attachmentContent)) throw new TypeError(`${label}.attachment_content must be an array.`);
    const text = readRequiredStringValue(record['text'], `${label}.text`);
    const sourceText = readRequiredStringValue(record['source_text'], `${label}.source_text`);
    if (unicodeCodePointLength(text) > MAX_CHAT_COMPOSER_TEXT_LENGTH || unicodeCodePointLength(sourceText) > MAX_CHAT_COMPOSER_TEXT_LENGTH) throw new TypeError(`${label} text exceeds the maximum length.`);
    return {
        convId: readRequiredNonEmptyStringValue(record['conv_id'], `${label}.conv_id`),
        userId: readRequiredPositiveIntegerValue(record['user_id'], `${label}.user_id`),
        text,
        sourceText,
        attachmentContent: attachmentContent,
        attachments: readRequiredJsonObjectArrayValue(record['attachments'], `${label}.attachments`),
        droppedAttachmentCount: readRequiredNonNegativeIntegerValue(record['dropped_attachment_count'], `${label}.dropped_attachment_count`),
        createdAtMs: readRequiredPositiveIntegerValue(record['created_at_ms'], `${label}.created_at_ms`),
        updatedAtMs: readRequiredPositiveIntegerValue(record['updated_at_ms'], `${label}.updated_at_ms`),
        clientId: readRequiredNonEmptyStringValue(record['client_id'], `${label}.client_id`)
    };
};

const decodeConversationDraftResponse = (value: ApiResponsePayload): ConversationDraftResponse => {
    const record = requireRecord(value, 'Conversation draft response');
    const draft = record['draft'];
    return {
        draft: draft === null || draft === undefined ? null : decodeConversationDraft(draft),
        revision: readRequiredNonNegativeIntegerValue(record['revision'], 'Conversation draft response.revision')
    };
};

const serializeConversationInputEnqueueRequest = (request: ConversationInputEnqueueRequest): JsonObject => ({
    'input_type': request.inputType,
    text: request.text,
    'prompt_history_text': request.promptHistoryText,
    'attachment_content': request.attachmentContent,
    'client_id': request.clientId,
    'client_request_id': request.clientRequestId,
    'fallback_to_prompt': request.fallbackToPrompt,
    ...(request.steeringTargetRequestId === undefined ? {} : { 'steering_target_request_id': request.steeringTargetRequestId }),
    ...(request.contentPreviewFeedback === undefined ? {} : { 'content_preview_feedback': request.contentPreviewFeedback })
});

const serializeConversationDraftSaveRequest = (request: ConversationDraftSaveRequest): JsonObject => ({
    text: request.text,
    'source_text': request.sourceText,
    'attachment_content': request.attachmentContent,
    'client_id': request.clientId,
    'client_sequence': request.clientSequence,
    'base_revision': request.baseRevision
});

export { decodeConversationDraftResponse, decodeConversationInputCreated, decodeConversationInputList, decodeConversationInputReceipt, serializeConversationDraftSaveRequest, serializeConversationInputEnqueueRequest };
export type { ConversationDraft, ConversationDraftResponse, ConversationDraftSaveRequest, ConversationInput, ConversationInputAdmission, ConversationInputEnqueueRequest, ConversationInputFailure, ConversationInputFailureCursor, ConversationInputListResponse, ConversationInputType };
