/* SoAI - Shared translation API contracts [frontend/assets/ts/core/api/contracts/translationContracts.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import type { ApiResponsePayload } from '@core/api/types/payload.ts';
import type { JsonObject, JsonValue } from '@core/types/jsonValues.ts';
import { assertExactRecordKeys, requireRecord } from '@core/types/payloadRecordReaders.ts';
import { readNullableNonNegativeIntegerValue, readRequiredNonNegativeIntegerValue } from '@core/types/payloadNumberReaders.ts';
import { readNullableTrimmedStringValue, readRequiredBooleanValue, readRequiredNonEmptyStringValue, readRequiredStringValue, readRequiredTrimmedString } from '@core/types/payloadValueReaders.ts';
import { readRequiredStringArrayValue } from '@core/types/payloadArrayReaders.ts';

type TranslationTextRequest = {
    type: 'text';
    model: string;
    targetLanguage: string;
    sourceLanguage?: string;
    timeoutSeconds?: number;
    register?: string;
    context?: string;
    glossary?: { source: string; target: string }[];
    items: { id: string; text: string; protectedLiterals?: string[]; protectedSpans?: { start: number; end: number }[] }[];
};

type TranslationAdmissionIdentity = { requestId: string; runtimeId: string };
const translationTaskPrefix = (owner: number | string): string => `soai::translation::${owner}::`;
const buildTranslationTaskId = (owner: number | string, requestId: string): string => `${translationTaskPrefix(owner)}${requestId}`;
const isOwnedTranslationTaskId = (owner: number, taskId: string): boolean => taskId.startsWith(translationTaskPrefix(owner));

interface TranslationReceipt {
    taskId: string;
}
interface TranslationContext {
    runtimeId: string;
    eligibleModels: string[];
    limits: Record<string, number>;
}
interface TranslationSegmentResult {
    id: string;
    start: number;
    end: number;
    status: 'translated' | 'failed' | 'not_started';
    text?: string;
}
interface TranslationItemResult {
    id: string;
    segments: TranslationSegmentResult[];
    translatedText?: string;
}
interface TranslationResult {
    outcome: 'complete' | 'partial' | 'failed' | 'cancelled';
    model: string;
    sourceLanguage: string;
    targetLanguage: string;
    items: TranslationItemResult[];
    executionProvenance: TranslationInvocationProvenance[];
}
interface TranslationInvocationProvenance {
    batchIndex: number;
    thinking: 'off' | 'on' | 'unknown';
    rolePolicy: string | null;
    finishReason: string | null;
    promptTokens: number | null;
    completionTokens: number | null;
    inferenceDurationMs: number | null;
    responseObserved: boolean;
    model: string;
    provider: string | null;
    promptFingerprint: string;
    parameterFingerprint: string;
}
interface TranslationTask {
    taskId: string;
    status: string;
    binding: { model: string; provider: string | null } | null;
    result: TranslationResult | null;
    cause: string | null;
    expiresAtMs: number | null;
}

const serializeTranslationSubmission = (request: TranslationTextRequest, identity: TranslationAdmissionIdentity): JsonObject => ({
    'request_id': identity.requestId,
    'runtime_id': identity.runtimeId,
    request: {
        type: request.type,
        model: request.model,
        'target_language': request.targetLanguage,
        ...(request.sourceLanguage !== undefined ? { 'source_language': request.sourceLanguage } : {}),
        ...(request.timeoutSeconds !== undefined ? { 'timeout_seconds': request.timeoutSeconds } : {}),
        ...(request.register !== undefined ? { register: request.register } : {}),
        ...(request.context !== undefined ? { context: request.context } : {}),
        ...(request.glossary !== undefined ? { glossary: request.glossary.map((entry) => ({ source: entry.source, target: entry.target })) } : {}),
        items: request.items.map((item) => ({
            id: item.id,
            text: item.text,
            ...(item.protectedLiterals !== undefined ? { 'protected_literals': [...item.protectedLiterals] } : {}),
            ...(item.protectedSpans !== undefined ? { 'protected_spans': item.protectedSpans.map((span) => ({ start: span.start, end: span.end })) } : {})
        }))
    }
});

const decodeTranslationReceipt = (value: ApiResponsePayload): TranslationReceipt => {
    const record = requireRecord(value, 'Translation receipt');
    return { taskId: readRequiredTrimmedString(record, 'task_id', 'Translation task identity') };
};

const decodeTranslationContext = (value: ApiResponsePayload): TranslationContext => {
    const record = requireRecord(value, 'Translation context');
    const models = readRequiredStringArrayValue(record['eligible_models'], 'Translation model references');
    if (models.some((model) => !model.trim()) || new Set(models).size !== models.length) throw new TypeError('Translation model references are invalid.');
    const limits: Record<string, number> = {};
    for (const [name, limit] of Object.entries(requireRecord(record['limits'], 'Translation limits'))) {
        limits[name] = readRequiredNonNegativeIntegerValue(limit, `Translation limit ${name}`);
    }
    return { runtimeId: readRequiredTrimmedString(record, 'runtime_id', 'Translation runtime'), eligibleModels: models, limits };
};

const decodeSegment = (value: JsonValue): TranslationSegmentResult => {
    const record = requireRecord(value, 'Translation segment');
    const id = readRequiredTrimmedString(record, 'id', 'Translation segment identity');
    const start = readRequiredNonNegativeIntegerValue(record['start'], 'Translation segment start');
    const end = readRequiredNonNegativeIntegerValue(record['end'], 'Translation segment end');
    if (end <= start) throw new TypeError('Translation segment range is invalid.');
    const status = record['status'];
    if (status === 'translated') return { id, start, end, status, text: readRequiredStringValue(record['text'], 'Translated segment text') };
    if ((status !== 'failed' && status !== 'not_started') || record['text'] !== undefined) throw new TypeError('Translation segment state is invalid.');
    return { id, start, end, status };
};

const decodeItem = (value: JsonValue): TranslationItemResult => {
    const record = requireRecord(value, 'Translation item');
    const rawSegments = record['segments'];
    if (!Array.isArray(rawSegments) || rawSegments.length > 256) throw new TypeError('Translation item segments are invalid.');
    const segments = rawSegments.map(decodeSegment);
    let lastEnd = 0;
    for (const segment of segments) {
        if (segment.start < lastEnd) throw new TypeError('Translation segment ranges overlap.');
        lastEnd = segment.end;
    }
    const item: TranslationItemResult = { id: readRequiredNonEmptyStringValue(record['id'], 'Translation item identity'), segments };
    if (record['translated_text'] !== undefined) {
        if (segments.some((segment) => segment.status !== 'translated')) throw new TypeError('An incomplete translation cannot contain assembled item text.');
        item.translatedText = readRequiredStringValue(record['translated_text'], 'Translated item text');
    }
    return item;
};

const decodeProvenance = (value: JsonValue): TranslationInvocationProvenance => {
    const record = requireRecord(value, 'Translation invocation provenance');
    assertExactRecordKeys(record, ['batch_index', 'thinking', 'role_policy', 'finish_reason', 'prompt_tokens', 'completion_tokens', 'inference_duration_ms', 'response_observed', 'model', 'provider', 'prompt_fingerprint', 'parameter_fingerprint'], 'Translation invocation provenance');
    const thinking = record['thinking'];
    if (thinking !== 'off' && thinking !== 'on' && thinking !== 'unknown') throw new TypeError('Translation reasoning mode is invalid.');
    return {
        batchIndex: readRequiredNonNegativeIntegerValue(record['batch_index'], 'Translation batch index'),
        thinking,
        rolePolicy: readNullableTrimmedStringValue(record['role_policy'], 'Translation role policy'),
        finishReason: readNullableTrimmedStringValue(record['finish_reason'], 'Translation finish reason'),
        promptTokens: readNullableNonNegativeIntegerValue(record['prompt_tokens'], 'Translation prompt tokens'),
        completionTokens: readNullableNonNegativeIntegerValue(record['completion_tokens'], 'Translation completion tokens'),
        inferenceDurationMs: readNullableNonNegativeIntegerValue(record['inference_duration_ms'], 'Translation duration'),
        responseObserved: readRequiredBooleanValue(record['response_observed'], 'Translation response observation'),
        model: readRequiredTrimmedString(record, 'model', 'Translation invocation model'),
        provider: readNullableTrimmedStringValue(record['provider'], 'Translation provider'),
        promptFingerprint: readRequiredTrimmedString(record, 'prompt_fingerprint', 'Translation prompt fingerprint'),
        parameterFingerprint: readRequiredTrimmedString(record, 'parameter_fingerprint', 'Translation parameter fingerprint')
    };
};

const decodeResult = (value: JsonValue | undefined): TranslationResult => {
    const record = requireRecord(value, 'Translation result');
    const outcome = record['outcome'];
    if (outcome !== 'complete' && outcome !== 'partial' && outcome !== 'failed' && outcome !== 'cancelled') throw new TypeError('Translation outcome is invalid.');
    const rawItems = record['items'];
    const rawProvenance = record['execution_provenance'];
    if (!Array.isArray(rawItems) || rawItems.length < 1 || rawItems.length > 16 || !Array.isArray(rawProvenance) || rawProvenance.length > 768) throw new TypeError('Translation result collections are invalid.');
    const items = rawItems.map(decodeItem);
    const segmentIds = items.flatMap((item) => item.segments.map((segment) => segment.id));
    if (new Set(items.map((item) => item.id)).size !== items.length || segmentIds.length > 256 || new Set(segmentIds).size !== segmentIds.length) throw new TypeError('Translation result identities are invalid.');
    if (outcome === 'complete' && items.some((item) => item.translatedText === undefined)) throw new TypeError('A complete translation requires every item.');
    const translated = items.flatMap((item) => item.segments).filter((segment) => segment.status === 'translated').length;
    if ((outcome === 'partial' && translated === 0) || (outcome === 'failed' && translated > 0)) throw new TypeError('Translation coverage disagrees with its outcome.');
    return {
        outcome,
        items,
        model: readRequiredTrimmedString(record, 'model', 'Translation model'),
        sourceLanguage: readRequiredTrimmedString(record, 'source_language', 'Translation source language'),
        targetLanguage: readRequiredTrimmedString(record, 'target_language', 'Translation target language'),
        executionProvenance: rawProvenance.map(decodeProvenance)
    };
};

const decodeTranslationTask = (value: ApiResponsePayload): TranslationTask => {
    const record = requireRecord(value, 'Owned translation task');
    const status = readRequiredTrimmedString(record, 'status', 'Translation task status');
    const result = record['result'] === null ? null : decodeResult(record['result']);
    if ((status === 'completed' && result?.outcome !== 'complete') || (result?.outcome === 'complete' && status !== 'completed')) throw new TypeError('Translation task and result disagree.');
    if ((status === 'cancelled' && result?.outcome !== 'cancelled') || (result?.outcome === 'cancelled' && status !== 'cancelled')) throw new TypeError('Translation cancellation state disagrees.');
    if ((result?.outcome === 'failed' || result?.outcome === 'partial') && status !== 'failed') throw new TypeError('Translation failure state disagrees.');
    const binding = record['binding'] === null ? null : requireRecord(record['binding'], 'Translation binding');
    const provider = binding?.['provider'];
    if (binding !== null && provider !== null && typeof provider !== 'string') throw new TypeError('Translation provider identity is invalid.');
    const cause = record['cause'];
    if (cause !== null && typeof cause !== 'string') throw new TypeError('Translation cause is invalid.');
    return {
        taskId: readRequiredTrimmedString(record, 'task_id', 'Translation task identity'),
        status,
        result,
        cause,
        binding: binding === null ? null : { model: readRequiredTrimmedString(binding, 'model', 'Translation model binding'), provider: typeof provider === 'string' ? provider : null },
        expiresAtMs: readNullableNonNegativeIntegerValue(record['expires_at_ms'], 'Translation retention expiry')
    };
};

const serializeTranslationAdmissionRetry = (submission: JsonObject, requestId: string): JsonObject => ({ ...submission, 'request_id': requestId });

export { serializeTranslationAdmissionRetry, decodeTranslationContext, decodeTranslationReceipt, decodeTranslationTask, serializeTranslationSubmission };
export type { TranslationAdmissionIdentity, TranslationContext, TranslationInvocationProvenance, TranslationItemResult, TranslationReceipt, TranslationResult, TranslationSegmentResult, TranslationTask, TranslationTextRequest };

export { buildTranslationTaskId, isOwnedTranslationTaskId };
