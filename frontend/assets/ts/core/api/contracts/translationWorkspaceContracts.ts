/* SoAI - Translation workspace wire contracts [frontend/assets/ts/core/api/contracts/translationWorkspaceContracts.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import type { TranslationAdmissionIdentity } from '@core/api/contracts/translationContracts.ts';
import { translationLanguages } from '@core/languageFlags.ts';
import { isUnicodeScalarText } from '@core/primitives/text.ts';
import type { ApiResponsePayload } from '@core/api/types/payload.ts';
import { isJsonObject, type JsonObject, type JsonValue } from '@core/types/jsonValues.ts';
import { requireRecord } from '@core/types/payloadRecordReaders.ts';
import { readRequiredPositiveIntegerValue } from '@core/types/payloadNumberReaders.ts';
import { readRequiredBooleanValue, readRequiredStringValue, readNullableTrimmedStringValue } from '@core/types/payloadValueReaders.ts';
import { readRequiredStringArrayValue } from '@core/types/payloadArrayReaders.ts';

interface TranslationWorkspaceDraft {
    text: string;
    sourceLanguage: string;
    targetLanguage: string;
    model: string | null;
}

interface TranslationWorkspace {
    userId: number;
    revision: string | null;
    draft: TranslationWorkspaceDraft;
    taskId: string | null;
    cancellationRequested: boolean;
    outcome: 'complete' | 'partial' | 'failed' | 'cancelled' | null;
    output: string | null;
    languageCodes: readonly string[];
    sourceLimitBytes: number;
}

const sourceTextByteLength = (text: string): number => new TextEncoder().encode(text).byteLength;
const validWorkspaceSource = (text: string, maximum: number): boolean => isUnicodeScalarText(text) && !text.includes('\0') && sourceTextByteLength(text) <= maximum;

const encodeWorkspaceDraft = (draft: TranslationWorkspaceDraft): JsonObject => ({
    text: draft.text,
    'source_language': draft.sourceLanguage,
    'target_language': draft.targetLanguage,
    model: draft.model
});

const serializeWorkspaceMutation = (userId: number, revision: string | null, draft: TranslationWorkspaceDraft): JsonObject => ({
    'intended_user_id': userId,
    'expected_revision': revision,
    draft: encodeWorkspaceDraft(draft)
});

const serializeWorkspaceAdmission = (userId: number, revision: string, draft: TranslationWorkspaceDraft, identity: TranslationAdmissionIdentity): JsonObject => ({
    ...serializeWorkspaceMutation(userId, revision, draft),
    'request_id': identity.requestId,
    'runtime_id': identity.runtimeId
});

const decodeWorkspaceDraft = (input: JsonValue | undefined): TranslationWorkspaceDraft => {
    if (!isJsonObject(input)) throw new TypeError('Translation workspace draft is invalid.');
    return {
        text: readRequiredStringValue(input['text'], 'Source text'),
        sourceLanguage: readRequiredStringValue(input['source_language'], 'Source language'),
        targetLanguage: readRequiredStringValue(input['target_language'], 'Target language'),
        model: readNullableTrimmedStringValue(input['model'], 'Translation model')
    };
};

const decodeWorkspaceRevision = (value: JsonValue | undefined): string | null => {
    if (value === null) return null;
    const revision = readRequiredStringValue(value, 'Workspace revision');
    if (!/^[0-9a-f]{32}$/u.test(revision)) throw new TypeError('Invalid workspace revision.');
    return revision;
};

const validWorkspaceLanguages = (draft: TranslationWorkspaceDraft, codes: readonly string[]): boolean => (draft.sourceLanguage === 'auto' || codes.includes(draft.sourceLanguage)) && codes.includes(draft.targetLanguage);

const decodeWorkspace = (input: ApiResponsePayload): TranslationWorkspace => {
    const record = requireRecord(input, 'Translation workspace');
    const revision = decodeWorkspaceRevision(record['revision']);
    const taskId = readNullableTrimmedStringValue(record['task_id'], 'Workspace task identity');
    const cancellationRequested = readRequiredBooleanValue(record['cancellation_requested'], 'Workspace cancellation');
    const outcome = record['outcome'];
    const output = record['output'];
    const codes = readRequiredStringArrayValue(record['language_codes'], 'Workspace language codes');
    const languageCodes = codes.filter((code) => code !== 'bh');
    const draft = decodeWorkspaceDraft(record['draft']);
    if (outcome !== null && outcome !== 'complete' && outcome !== 'partial' && outcome !== 'failed' && outcome !== 'cancelled') throw new TypeError('Invalid workspace outcome.');
    if (outcome === 'complete' ? typeof output !== 'string' : output !== null) throw new TypeError('Workspace outcome does not match its output.');
    if ((taskId !== null && outcome !== null) || (taskId === null && cancellationRequested) || (revision === null && (taskId !== null || outcome !== null))) throw new TypeError('Invalid workspace lifecycle state.');
    if (!languageCodes.length || new Set(codes).size !== codes.length || languageCodes.some((code) => !translationLanguages.has(code)) || !validWorkspaceLanguages(draft, revision === null ? languageCodes : [...languageCodes, 'bh'])) throw new TypeError('Invalid workspace language selection.');
    return {
        userId: readRequiredPositiveIntegerValue(record['user_id'], 'Workspace account'),
        revision,
        draft,
        taskId,
        cancellationRequested,
        outcome,
        output: typeof output === 'string' ? output : null,
        languageCodes,
        sourceLimitBytes: readRequiredPositiveIntegerValue(record['source_limit_bytes'], 'Workspace source byte limit')
    };
};

export { decodeWorkspace, decodeWorkspaceRevision, decodeWorkspaceDraft, encodeWorkspaceDraft, serializeWorkspaceMutation, serializeWorkspaceAdmission };
export type { TranslationWorkspace, TranslationWorkspaceDraft };

export { sourceTextByteLength, validWorkspaceLanguages, validWorkspaceSource };
