/* SoAI - Studio admission and owned history contracts [frontend/assets/ts/core/api/contracts/studioContracts.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { isStudioDeliveryFormat, isStudioDeliveryQuality, type StudioDeliveryFormat } from '@core/studio/deliveryEncoding.ts';
import { isStudioNoisePercent } from '@core/studio/noise.ts';
import type { ApiResponsePayload } from '@core/api/types/payload.ts';
import type { JsonObject, JsonValue } from '@core/types/jsonValues.ts';
import { requireRecord } from '@core/types/payloadRecordReaders.ts';
import { readNullableNonNegativeIntegerValue, readRequiredNonNegativeIntegerValue, readRequiredPositiveIntegerValue, readRequiredPositiveSafeIntegerValue } from '@core/types/payloadNumberReaders.ts';
import { readNullableTrimmedStringValue, readRequiredBooleanValue, readRequiredEnumValue, readRequiredNonEmptyStringValue, readRequiredStringValue, readRequiredTrimmedString } from '@core/types/payloadValueReaders.ts';
import { parseAcceptedTaskId } from '@core/tasks/operationPayloads.ts';
import { readStudioInferenceProgress, type StudioInferenceProgress } from '@core/api/contracts/studioInferenceProgress.ts';

type StudioOperation = 'image_generation' | 'image_edit' | 'image_upscale';
type StudioInputReference = { workspacePath: string; expectedSha256?: string };
type StudioTranslationReference = { taskId: string; positiveItemId: string; negativeItemId?: string };
type StudioOutputReference = { taskId: string; index: number };
type StudioAdmissionIdentity = { requestId: string; runtimeId: string };
type StudioRequestBase = { model: string; parameters: JsonObject; overrides: JsonObject; noisePercent?: number; deliveryFormat?: StudioDeliveryFormat; deliveryQuality?: number };
type StudioGeometry = { width: number; height: number };
type StudioFollowUpUpscale = { model: string; outputSize: StudioGeometry };
type StudioPrompt = { prompt: string; translation?: StudioTranslationReference; totalCount?: number; outputSize?: StudioGeometry; followUpUpscale?: StudioFollowUpUpscale };
type StudioImageRequest = StudioRequestBase & (({ operation: 'image_generation' } & StudioPrompt) | ({ operation: 'image_edit'; references: StudioInputReference[]; mask: StudioInputReference | null; sourceOutput?: StudioOutputReference } & StudioPrompt) | { operation: 'image_upscale'; source: StudioInputReference; target: { width: number; height: number }; sourceOutput?: StudioOutputReference });
type StudioPublication = 'saved' | 'unsaved' | 'uncertain';
type StudioAvailability = 'available' | 'missing' | 'replaced' | 'unverified';
type StudioError = { code: string; message: string; parameter: string | null; details: JsonObject | null };
type StudioDeletionPhase = 'pending' | 'cancelling' | 'cleaning' | 'deleted' | 'failed';
type StudioDeletionFailure = StudioError & { traceId: string | null };
type StudioDeletionState = { requestId: string; phase: StudioDeletionPhase; error: StudioDeletionFailure | null; updatedAtMs: number };
type StudioFollowUp = { state: 'pending' | 'admitted' | 'failed' | 'cancelled'; taskId: string | null; error: StudioError | null; delivered: boolean; childStatus?: string | null };
type StudioOutput = { index: number; executedModel?: string } & ({ type: 'pending'; publication: 'unsaved'; availability: 'unverified' } | { type: 'unproduced'; attempt: 'not_started' | 'unconfirmed' } | { type: 'blocked'; reason: 'content_filter' } | { type: 'failed'; error: StudioError } | { type: 'produced'; publication: StudioPublication; availability: StudioAvailability; verifiedAtMs: number | null; contentType: string; width: number; height: number; sizeBytes: number; actualSeed: string | null; workspacePath: string | null; sha256: string | null; followUp: StudioFollowUp | null });
type StudioOutputProgress = { total: number; saved: number; failed: number; blocked: number; settled: number };
type StudioOutputPage = { outputs: StudioOutput[]; nextAfterIndex: number | null; outputProgress: StudioOutputProgress | null; outputRefresh: StudioOutputRefresh[] | null };
type StudioTaskTitle = { title: string | null; titleRevision: number };
type StudioTaskIdentity = StudioTaskTitle & { taskId: string; filesAccessible?: boolean; deletion: StudioDeletionState | null; origin: StudioOrigin; cleanupPending: boolean; status: string; createdAtMs: number; updatedAtMs: number; completedAtMs: number | null; cancellationRequestedAtMs: number | null; errorType: string | null; publicErrorMessage: string | null; publicError: StudioError | null };
type StudioTaskSummary = StudioTaskIdentity & ({ imageUnavailable: true } | { imageUnavailable: false; operation: StudioOperation; model: string; prompt: string | null; outputCount: number; outputs: StudioOutput[]; outputProgress: StudioOutputProgress | null });
type StudioOutputRefresh = { index: number; outcome: 'observed' } | { index: number; outcome: 'inconclusive' | 'not_started'; error: StudioError };
type StudioTaskDetail = StudioTaskSummary & { comparisonSourceAvailable?: boolean; effectiveDeliveryFormat?: StudioDeliveryFormat; inferenceProgress?: StudioInferenceProgress; requested: JsonObject | null; executedModel: string | null; resolvedParameters: JsonObject | null; execution: JsonObject | null; provenance: JsonObject | null; outputRefresh: StudioOutputRefresh[] | null };
type StudioHistoryPage = { tasks: StudioTaskSummary[]; nextCursor: string | null; total: number | null };
type StudioOrigin = { type: 'studio' } | { type: 'chat'; conversationId: string | null };

const STUDIO_PROMPT_MAX_CHARS = 32_000;
const STUDIO_SEED_MAX = 2n ** 63n - 1n;
const STUDIO_SEED_PATTERN = /^(0|[1-9][0-9]*)$/u;
const isStudioSeedText = (value: string): boolean => STUDIO_SEED_PATTERN.test(value) && BigInt(value) <= STUDIO_SEED_MAX;

const serializeReference = (reference: StudioInputReference): JsonObject => ({ 'workspace_path': reference.workspacePath, ...(reference.expectedSha256 === undefined ? {} : { 'expected_sha256': reference.expectedSha256 }) });

const readStudioOutputIndex = (value: JsonValue | undefined): number => {
    const index = readRequiredNonNegativeIntegerValue(value, 'Studio output index');
    if (index >= Number.MAX_SAFE_INTEGER) throw new TypeError('Studio output index is invalid.');
    return index;
};

const serializeStudioSubmission = (request: StudioImageRequest, identity: StudioAdmissionIdentity): JsonObject => {
    const common: JsonObject = { 'request_id': identity.requestId, 'runtime_id': identity.runtimeId, operation: request.operation, model: request.model, parameters: structuredClone(request.parameters), overrides: structuredClone(request.overrides) };
    if (request.noisePercent !== undefined) {
        if (!isStudioNoisePercent(request.noisePercent)) throw new TypeError('Studio output noise must be a whole percentage from 0 to 100.');
        common['noise_percent'] = request.noisePercent;
    }
    const { deliveryFormat, deliveryQuality } = request;
    if (deliveryFormat !== undefined) {
        if (!isStudioDeliveryFormat(deliveryFormat)) throw new TypeError('Studio delivery format is invalid.');
        common['delivery_format'] = deliveryFormat;
    }
    if (deliveryQuality !== undefined) {
        if (deliveryFormat === undefined || deliveryFormat === 'default' || !isStudioDeliveryQuality(deliveryQuality)) throw new TypeError('Studio delivery quality is invalid.');
        common['delivery_quality'] = deliveryQuality;
    }
    if (request.operation !== 'image_generation' && request.sourceOutput !== undefined) common['source_output'] = { 'task_id': request.sourceOutput.taskId, index: readStudioOutputIndex(request.sourceOutput.index) };
    if (request.operation === 'image_upscale') return { ...common, source: serializeReference(request.source), target: { ...request.target } };
    common['prompt'] = request.prompt;
    if (request.totalCount !== undefined) {
        if (request.parameters['image_count'] !== undefined) throw new TypeError('Studio total cannot include an invocation count.');
        common['total_count'] = readRequiredPositiveSafeIntegerValue(request.totalCount, 'Studio total');
    }
    if (request.translation !== undefined) common['translation'] = { 'task_id': request.translation.taskId, 'positive_item_id': request.translation.positiveItemId, ...(request.translation.negativeItemId === undefined ? {} : { 'negative_item_id': request.translation.negativeItemId }) };
    if (request.outputSize !== undefined) common['output_size'] = { ...request.outputSize };
    if (request.followUpUpscale !== undefined) common['follow_up_upscale'] = { model: request.followUpUpscale.model, 'output_size': { ...request.followUpUpscale.outputSize } };
    if (request.operation === 'image_edit') {
        common['references'] = request.references.map(serializeReference);
        common['mask'] = request.mask === null ? null : serializeReference(request.mask);
    }
    return common;
};

const decodeStudioReceipt = (payload: ApiResponsePayload): { taskId: string } => ({ taskId: parseAcceptedTaskId(payload, 'Studio admission') });

const decodeOperation = (value: JsonValue | undefined): StudioOperation => {
    if (value !== 'image_generation' && value !== 'image_edit' && value !== 'image_upscale') throw new TypeError('Studio operation is invalid.');
    return value;
};
const decodePublication = (value: JsonValue | undefined): StudioPublication => {
    if (value !== 'saved' && value !== 'unsaved' && value !== 'uncertain') throw new TypeError('Studio publication is invalid.');
    return value;
};
const decodeAvailability = (value: JsonValue | undefined): StudioAvailability => {
    if (value !== 'available' && value !== 'missing' && value !== 'replaced' && value !== 'unverified') throw new TypeError('Studio availability is invalid.');
    return value;
};
const decodeStudioError = (value: JsonValue | undefined, label: string): StudioError => {
    const error = requireRecord(value, label);
    return { code: readRequiredNonEmptyStringValue(error['code'], `${label} code`), message: readRequiredNonEmptyStringValue(error['message'], `${label} message`), parameter: error['param'] === null ? null : readRequiredStringValue(error['param'], `${label} parameter`), details: error['details'] === null ? null : requireRecord(error['details'], `${label} details`) };
};
const STUDIO_DELETION_PHASES: readonly StudioDeletionPhase[] = ['pending', 'cancelling', 'cleaning', 'deleted', 'failed'];
const decodeStudioDeletionFailure = (value: JsonValue | undefined): StudioDeletionFailure | null => {
    if (value === null) return null;
    const record = requireRecord(value, 'Studio deletion error');
    return { ...decodeStudioError({ ...record, details: record['details'] ?? null }, 'Studio deletion error'), traceId: readNullableTrimmedStringValue(record['trace_id'] ?? null, 'Studio deletion trace') };
};
const decodeStudioDeletionPhase = (record: JsonObject): Omit<StudioDeletionState, 'requestId'> => {
    const phase = readRequiredEnumValue(record['phase'], 'Studio deletion phase', STUDIO_DELETION_PHASES);
    const error = decodeStudioDeletionFailure(record['error']);
    if ((phase === 'failed') !== (error !== null)) throw new TypeError('Studio deletion failure is inconsistent.');
    return { phase, error, updatedAtMs: readRequiredPositiveSafeIntegerValue(record['updated_at_ms'], 'Studio deletion update time') };
};
const decodeStudioDeletionState = (value: JsonValue | undefined): StudioDeletionState | null => {
    if (value === undefined || value === null) return null;
    const record = requireRecord(value, 'Studio deletion');
    return { requestId: readRequiredNonEmptyStringValue(record['request_id'], 'Studio deletion request'), ...decodeStudioDeletionPhase(record) };
};
const decodeStudioOutputRefresh = (value: JsonValue): StudioOutputRefresh => {
    const record = requireRecord(value, 'Studio output refresh');
    const index = readStudioOutputIndex(record['index']);
    const outcome = readRequiredEnumValue(record['outcome'], 'Studio output refresh outcome', ['observed', 'inconclusive', 'not_started']);
    if (outcome === 'observed') {
        if (record['error'] !== null) throw new TypeError('An observed Studio output refresh has no error.');
        return { index, outcome };
    }
    return { index, outcome, error: decodeStudioError(record['error'], 'Studio output refresh error') };
};
const decodeStudioOutputRefreshes = (value: JsonValue | undefined, outputs: readonly StudioOutput[]): StudioOutputRefresh[] | null => {
    if (value === undefined) return null;
    if (!Array.isArray(value)) throw new TypeError('Studio output refresh is invalid.');
    const refreshes = value.map(decodeStudioOutputRefresh);
    const producedIndices = new Set(outputs.filter((output) => output.type === 'produced').map((output) => output.index));
    if (refreshes.some((refresh, position) => !producedIndices.has(refresh.index) || (position > 0 && refresh.index <= (refreshes[position - 1]?.index ?? -1)))) throw new TypeError('Studio output refresh coverage is invalid.');
    return refreshes;
};
const decodeStudioFollowUp = (value: JsonValue | undefined): StudioFollowUp | null => {
    if (value === undefined) return null;
    const record = requireRecord(value, 'Studio follow-up upscale');
    const state = readRequiredEnumValue(record['state'], 'Studio follow-up state', ['pending', 'admitted', 'failed', 'cancelled']);
    const taskId = record['task_id'] === null ? null : readRequiredNonEmptyStringValue(record['task_id'], 'Studio follow-up task');
    const error = record['error'] === null ? null : decodeStudioError(record['error'], 'Studio follow-up error');
    const delivered = readRequiredBooleanValue(record['delivered'], 'Studio follow-up delivery');
    if ((state === 'admitted') !== (taskId !== null) || (state === 'failed') !== (error !== null) || (delivered && state !== 'admitted')) throw new TypeError('Studio follow-up state is inconsistent.');
    const childStatus = readNullableTrimmedStringValue(record['child_status'], 'Studio follow-up child status');
    if (childStatus !== null && taskId === null) throw new TypeError('Studio follow-up status has no child task.');
    return { state, taskId, error, delivered, childStatus };
};
const decodeStudioOutput = (value: JsonValue): StudioOutput => {
    const record = requireRecord(value, 'Studio output');
    const index = readStudioOutputIndex(record['index']);
    const identity = { index, ...(record['executed_model'] === undefined ? {} : { executedModel: readRequiredTrimmedString(record, 'executed_model', 'Studio output model') }) };
    const type = record['type'];
    if (type === 'blocked') return { ...identity, type, reason: readRequiredEnumValue(record['reason'], 'Studio blocked output reason', ['content_filter']) };
    if (type === 'unproduced') return { ...identity, type, attempt: readRequiredEnumValue(record['attempt'], 'Studio unproduced output attempt', ['not_started', 'unconfirmed']) };
    if (type === 'failed') return { ...identity, type, error: decodeStudioError(record['error'], 'Studio output error') };
    if (type === undefined && record['publication'] === 'unsaved' && record['availability'] === 'unverified') return { ...identity, type: 'pending', publication: 'unsaved', availability: 'unverified' };
    if (type !== 'produced') throw new TypeError('Studio output type is invalid.');
    const publication = decodePublication(record['publication']);
    const availability = decodeAvailability(record['availability']);
    if (publication !== 'saved' && availability !== 'unverified') throw new TypeError('Unsaved Studio output cannot have saved-file availability.');
    const actualSeed = readNullableTrimmedStringValue(record['actual_seed'], 'Studio actual seed');
    if (actualSeed !== null && (!/^(?:0|-?[1-9][0-9]*)$/.test(actualSeed) || actualSeed.length > 21 || BigInt(actualSeed) < -(2n ** 63n) || BigInt(actualSeed) >= 2n ** 64n)) throw new TypeError('Studio actual seed must be exact decimal text.');
    return { ...identity, type, publication, availability, actualSeed, verifiedAtMs: readNullableNonNegativeIntegerValue(record['verified_at_ms'], 'Studio verification time'), contentType: readRequiredNonEmptyStringValue(record['content_type'], 'Studio image content type'), width: readRequiredPositiveIntegerValue(record['width'], 'Studio image width'), height: readRequiredPositiveIntegerValue(record['height'], 'Studio image height'), sizeBytes: readRequiredPositiveIntegerValue(record['size_bytes'], 'Studio image size'), workspacePath: readNullableTrimmedStringValue(record['workspace_path'], 'Studio workspace path'), sha256: readNullableTrimmedStringValue(record['sha256'], 'Studio output SHA-256'), followUp: decodeStudioFollowUp(record['follow_up']) };
};

const decodeStudioOutputProgress = (value: JsonValue | undefined): StudioOutputProgress | null => {
    if (value === undefined) return null;
    const record = requireRecord(value, 'Studio output progress');
    const total = readRequiredPositiveSafeIntegerValue(record['total'], 'Studio total');
    const saved = readRequiredNonNegativeIntegerValue(record['saved'], 'Studio saved count');
    const failed = readRequiredNonNegativeIntegerValue(record['failed'], 'Studio failed count');
    const blocked = readRequiredNonNegativeIntegerValue(record['blocked'], 'Studio blocked count');
    const settled = readRequiredNonNegativeIntegerValue(record['settled'], 'Studio settled count');
    if (settled > total || saved + failed + blocked !== settled) throw new TypeError('Studio output progress is inconsistent.');
    return { total, saved, failed, blocked, settled };
};

const decodeStudioOutputs = (payload: ApiResponsePayload): StudioOutputPage => {
    const record = requireRecord(payload, 'Studio output page');
    const values = record['outputs'];
    if (!Array.isArray(values) || values.length > 50) throw new TypeError('Studio output page is invalid.');
    const outputProgress = decodeStudioOutputProgress(record['output_progress']);
    const outputs = values.map(decodeStudioOutput);
    if (outputs.some((output, position) => output.type === 'pending' || output.type === 'unproduced' || output.index >= (outputProgress?.total ?? 10) || output.index <= (outputs[position - 1]?.index ?? -1))) throw new TypeError('Studio output page order or coverage is invalid.');
    const nextAfterIndex = record['next_after_index'] === null ? null : readStudioOutputIndex(record['next_after_index']);
    if (nextAfterIndex !== null && nextAfterIndex !== outputs.at(-1)?.index) throw new TypeError('Studio output cursor is invalid.');
    return { outputs, nextAfterIndex, outputProgress, outputRefresh: decodeStudioOutputRefreshes(record['output_refresh'], outputs) };
};

const serializeStudioTitle = (title: string, revision: number): JsonObject => ({ title, 'expected_title_revision': revision });

const decodeStudioTaskTitle = (payload: ApiResponsePayload): StudioTaskTitle => {
    const record = requireRecord(payload, 'Studio title');
    return {
        title: record['title'] == null ? null : readNullableTrimmedStringValue(record['title'], 'Studio title'),
        titleRevision: record['title_revision'] === undefined ? 0 : readRequiredNonNegativeIntegerValue(record['title_revision'], 'Studio title revision')
    };
};

const decodeStudioOrigin = (value: JsonValue | undefined): StudioOrigin => {
    if (value === undefined || value === null) return { type: 'studio' };
    const record = requireRecord(value, 'Studio origin');
    if (record['type'] === 'chat') return { type: 'chat', conversationId: readNullableTrimmedStringValue(record['conversation_id'] ?? null, 'Studio origin conversation') };
    return { type: 'studio' };
};

const decodeStudioTask = (payload: ApiResponsePayload): StudioTaskSummary => {
    const record = requireRecord(payload, 'Studio task');
    const filesAccessible = record['files_accessible'];
    if (filesAccessible !== undefined && typeof filesAccessible !== 'boolean') throw new TypeError('Studio file access must be a boolean.');
    const common: StudioTaskIdentity = {
        ...(filesAccessible === undefined ? {} : { filesAccessible }),
        ...decodeStudioTaskTitle(record),
        taskId: readRequiredTrimmedString(record, 'task_id', 'Studio task identity'),
        deletion: decodeStudioDeletionState(record['deletion']),
        origin: decodeStudioOrigin(record['origin']),
        cleanupPending: record['cleanup_pending'] === true,
        status: readRequiredTrimmedString(record, 'status', 'Studio task status'),
        createdAtMs: readRequiredNonNegativeIntegerValue(record['created_at_ms'], 'Studio creation time'),
        updatedAtMs: readRequiredNonNegativeIntegerValue(record['updated_at_ms'], 'Studio update time'),
        completedAtMs: readNullableNonNegativeIntegerValue(record['completed_at_ms'], 'Studio completion time'),
        cancellationRequestedAtMs: readNullableNonNegativeIntegerValue(record['cancellation_requested_at_ms'], 'Studio cancellation time'),
        errorType: readNullableTrimmedStringValue(record['error_type'], 'Studio error type'),
        publicErrorMessage: readNullableTrimmedStringValue(record['public_error_message'], 'Studio error message'),
        publicError: record['public_error'] == null ? null : decodeStudioError(record['public_error'], 'Studio terminal error')
    };
    if (record['image_unavailable'] === true) return { ...common, imageUnavailable: true };
    const outputCount = readRequiredPositiveIntegerValue(record['output_count'], 'Studio output count');
    const outputProgress = decodeStudioOutputProgress(record['output_progress']);
    const values = record['outputs'];
    if (outputCount > (outputProgress === null ? 10 : 1) || !Array.isArray(values) || values.length !== outputCount) throw new TypeError('Studio output coverage is invalid.');
    const outputs = values.map(decodeStudioOutput);
    if (outputs.some((output, index) => (outputProgress === null ? output.index !== index : output.index >= outputProgress.total))) throw new TypeError('Studio output order is invalid.');
    return { ...common, imageUnavailable: false, operation: decodeOperation(record['operation']), model: readRequiredTrimmedString(record, 'model', 'Studio requested model'), prompt: record['prompt'] == null ? null : readNullableTrimmedStringValue(record['prompt'], 'Studio prompt'), outputCount, outputs, outputProgress };
};

const decodeStudioDetail = (payload: ApiResponsePayload): StudioTaskDetail => {
    const summary = decodeStudioTask(payload);
    const record = requireRecord(payload, 'Studio detail');
    const outputRefresh = decodeStudioOutputRefreshes(record['output_refresh'], summary.imageUnavailable ? [] : summary.outputs);
    if (summary.imageUnavailable) return { ...summary, requested: null, executedModel: null, resolvedParameters: null, execution: null, provenance: null, outputRefresh };
    const comparison = record['comparison_source_available'];
    if (comparison !== undefined && typeof comparison !== 'boolean') throw new TypeError('Studio comparison availability must be a boolean.');
    const effectiveDeliveryFormat = record['effective_delivery_format'];
    if (effectiveDeliveryFormat !== undefined && !isStudioDeliveryFormat(effectiveDeliveryFormat)) throw new TypeError('Studio effective format is invalid.');
    const inferenceProgress = readStudioInferenceProgress(record['studio_inference_progress']);
    return { ...summary, ...(inferenceProgress === null ? {} : { inferenceProgress }), outputRefresh, comparisonSourceAvailable: comparison === true, ...(effectiveDeliveryFormat === undefined ? {} : { effectiveDeliveryFormat }), requested: requireRecord(record['requested'], 'Studio requested recipe'), executedModel: readRequiredTrimmedString(record, 'executed_model', 'Studio executed model'), resolvedParameters: record['resolved_parameters'] == null ? null : requireRecord(record['resolved_parameters'], 'Studio resolved parameters'), execution: requireRecord(record['execution'], 'Studio execution'), provenance: record['provenance'] == null ? null : requireRecord(record['provenance'], 'Studio provenance') };
};

const decodeStudioHistory = (payload: ApiResponsePayload): StudioHistoryPage => {
    const record = requireRecord(payload, 'Studio history');
    const tasks = record['tasks'];
    if (!Array.isArray(tasks) || tasks.length > 50) throw new TypeError('Studio history page is invalid.');
    const total = record['total'] === undefined ? null : readRequiredNonNegativeIntegerValue(record['total'], 'Studio history total');
    if (total !== null && (total < tasks.length || total > 1000)) throw new TypeError('Studio history total is invalid.');
    return { tasks: tasks.map(decodeStudioTask), nextCursor: readNullableTrimmedStringValue(record['next_cursor'], 'Studio history cursor'), total };
};

export { decodeStudioDeletionPhase, decodeStudioError, isStudioSeedText, STUDIO_PROMPT_MAX_CHARS, STUDIO_SEED_MAX, STUDIO_SEED_PATTERN, serializeStudioTitle, decodeStudioTaskTitle, decodeStudioReceipt, decodeStudioDetail, decodeStudioHistory, decodeStudioOutputs, decodeStudioTask, readStudioOutputIndex, serializeStudioSubmission };
export type { StudioDeletionFailure, StudioDeletionPhase, StudioDeletionState, StudioFollowUp, StudioFollowUpUpscale, StudioGeometry, StudioOperation, StudioTaskTitle, StudioAdmissionIdentity, StudioError, StudioOrigin, StudioOutputRefresh, StudioImageRequest, StudioInputReference, StudioOutputReference, StudioTranslationReference, StudioTaskSummary, StudioTaskDetail, StudioHistoryPage, StudioOutput, StudioOutputPage, StudioOutputProgress };
