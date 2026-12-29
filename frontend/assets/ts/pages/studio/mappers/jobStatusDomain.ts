/* SoAI - Studio job status and error presentation [frontend/assets/ts/pages/studio/mappers/jobStatusDomain.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import type { StudioOperation, StudioTaskSummary } from '@core/api/contracts/studioContracts.ts';
import { readApiErrorDetail, readApiErrorMetadataPath, readApiErrorParameter } from '@core/api/errorPayloads.ts';
import type { APIError } from '@core/apiError.ts';
import { isJsonObject } from '@core/types/jsonValues.ts';
import { resolveOperationCauseMessage } from '@core/errors/operationCausePresentation.ts';
import { i18n } from '@core/i18n/index.ts';
import { resolveImageErrorMessage } from '@core/models/imageErrorPresentation.ts';
import { isCancelledTaskStatus, isTerminalTaskStatus } from '@core/tasks/operationPayloads.ts';
import { isCancellationPending } from '@pages/studio/state/jobCancellationDomain.ts';
import type { StudioFailure, StudioJob } from '@pages/studio/contracts/sessionDomain.ts';

type StudioStatusKey = 'unreadable' | 'submitting' | 'checking' | 'rejected' | 'unknown' | 'cancelling' | 'uncertain' | 'unavailable' | 'completed' | 'interrupted' | 'partial' | 'blocked' | 'failed' | 'cancelled' | 'starting' | 'running' | 'queued';
type StudioTone = 'neutral' | 'blue' | 'success' | 'warning' | 'error';

interface StudioStatus {
    readonly key: StudioStatusKey;
    readonly label: string;
    readonly tone: StudioTone;
    readonly phase: string;
}

const TONE_CLASS: Readonly<Record<StudioTone, string>> = { neutral: 'neutral', blue: 'status-blue', success: 'success', warning: 'warning', error: 'error' };
const UPSCALER_UNAVAILABLE_REASON = 'image_upscaler_unavailable';

type StudioErrorCopyKey = 'memory' | 'interrupted' | 'backend' | 'unsupported' | 'parameter' | 'referenceCount' | 'sourceTooLarge' | 'upscalerUnavailable' | 'prompt' | 'record' | 'runtime' | 'deletionBusy' | 'deletionUnavailable' | 'deleted' | 'filesRetained' | 'deletionExpired';

const REASON_KEYS: Readonly<Partial<Record<string, StudioErrorCopyKey>>> = {
    'image_execution_interrupted': 'interrupted',
    'image_backend_not_installed': 'backend',
    'image_backend_unavailable': 'backend',
    'image_model_unavailable': 'backend',
    'image_model_not_local': 'backend',
    'image_profile_unavailable': 'backend',
    'image_tokenizer_unavailable': 'backend',
    'backend_runtime_incompatible': 'backend',
    'image_input_too_large': 'sourceTooLarge',
    [UPSCALER_UNAVAILABLE_REASON]: 'upscalerUnavailable',
    'image_parameter_invalid': 'parameter',
    'image_size_unsupported': 'parameter',
    'image_request_field_invalid': 'parameter',
    'image_reference_count_unsupported': 'referenceCount',
    'image_prompt_too_long': 'prompt',
    'image_mask_required': 'unsupported',
    'image_mask_unsupported': 'unsupported',
    'image_mask_size_unsupported': 'unsupported',
    'image_format_unsupported': 'unsupported',
    'image_alpha_unsupported': 'unsupported',
    'image_runtime_extensions_unsupported': 'unsupported',
    'image_contract_changed': 'backend',
    'stale_runtime_context': 'runtime',
    'invalid_record': 'record',
    'studio_deletion_in_progress': 'deletionBusy',
    'studio_creation_unavailable': 'deletionUnavailable',
    'studio_creation_deleted': 'deleted',
    'studio_deletion_files_retained': 'filesRetained',
    'studio_deletion_expired': 'deletionExpired'
};

const CODE_KEYS: Readonly<Partial<Record<string, StudioErrorCopyKey>>> = {
    'accelerator_memory_exhausted': 'memory',
    'system_memory_exhausted': 'memory',
    'plugin_unavailable_error': 'backend',
    'plugin_initializing_error': 'backend',
    'plugin_disabled_error': 'backend',
    'model_stopped_error': 'backend',
    'model_deleted_error': 'backend'
};

const isTaskTerminal = (task: StudioTaskSummary | null): boolean => task !== null && isTerminalTaskStatus(task.status);

const submissionFailure = (job: StudioJob): StudioFailure | null => (job.task === null ? (job.local?.error ?? null) : null);

const definitiveSubmissionFailure = (job: StudioJob): StudioFailure | null => {
    const failure = submissionFailure(job);
    return failure !== null && job.taskId === null && failure.code !== 'unknown' ? failure : null;
};

const STATUS_LABELS: Readonly<Record<StudioStatusKey, () => string>> = {
    unreadable: () => i18n.t('studio.status.unreadable'),
    submitting: () => i18n.t('studio.status.submitting'),
    checking: () => i18n.t('studio.status.checking'),
    rejected: () => i18n.t('studio.status.rejected'),
    unknown: () => i18n.t('studio.status.unknown'),
    cancelling: () => i18n.t('studio.status.cancelling'),
    uncertain: () => i18n.t('studio.status.uncertain'),
    unavailable: () => i18n.t('studio.status.unavailable'),
    completed: () => i18n.t('studio.status.completed'),
    interrupted: () => i18n.t('studio.status.interrupted'),
    partial: () => i18n.t('studio.status.partial'),
    blocked: () => i18n.t('studio.status.blocked'),
    failed: () => i18n.t('studio.status.failed'),
    cancelled: () => i18n.t('studio.status.cancelled'),
    starting: () => i18n.t('studio.status.starting'),
    running: () => i18n.t('studio.status.running'),
    queued: () => i18n.t('studio.status.queued')
};

const ERROR_COPY: Readonly<Record<StudioErrorCopyKey, { title(): string; action(): string }>> = {
    memory: { title: () => i18n.t('studio.errors.memory.title'), action: () => i18n.t('studio.errors.memory.action') },
    interrupted: { title: () => i18n.t('studio.errors.interrupted.title'), action: () => i18n.t('studio.errors.interrupted.action') },
    backend: { title: () => i18n.t('studio.errors.backend.title'), action: () => i18n.t('studio.errors.backend.action') },
    unsupported: { title: () => i18n.t('studio.errors.unsupported.title'), action: () => i18n.t('studio.errors.unsupported.action') },
    parameter: { title: () => i18n.t('studio.errors.parameter.title'), action: () => i18n.t('studio.errors.parameter.action') },
    referenceCount: { title: () => i18n.t('studio.errors.referenceCount.title'), action: () => i18n.t('studio.errors.referenceCount.action') },
    sourceTooLarge: { title: () => i18n.t('studio.errors.sourceTooLarge.title'), action: () => i18n.t('studio.errors.sourceTooLarge.action') },
    upscalerUnavailable: { title: () => i18n.t('studio.upscaler.label'), action: () => i18n.t('studio.output.errorUpscalerUnavailable') },
    prompt: { title: () => i18n.t('studio.errors.prompt.title'), action: () => i18n.t('studio.errors.prompt.action') },
    record: { title: () => i18n.t('studio.errors.record.title'), action: () => i18n.t('studio.errors.record.action') },
    runtime: { title: () => i18n.t('studio.errors.runtime.title'), action: () => i18n.t('studio.errors.runtime.action') },
    deletionBusy: { title: () => i18n.t('studio.errors.deletionBusy.title'), action: () => i18n.t('studio.errors.deletionBusy.action') },
    deletionUnavailable: { title: () => i18n.t('studio.errors.deletionUnavailable.title'), action: () => i18n.t('studio.errors.deletionUnavailable.action') },
    deleted: { title: () => i18n.t('studio.errors.deleted.title'), action: () => i18n.t('studio.errors.deleted.action') },
    filesRetained: { title: () => i18n.t('studio.errors.filesRetained.title'), action: () => i18n.t('studio.errors.filesRetained.action') },
    deletionExpired: { title: () => i18n.t('studio.errors.deletionExpired.title'), action: () => i18n.t('studio.errors.deletionExpired.action') }
};

const status = (key: StudioStatusKey, tone: StudioTone, phase = ''): StudioStatus => ({ key, label: STATUS_LABELS[key](), tone, phase });

const runningLabel = (operation: StudioOperation): string => (operation === 'image_edit' ? i18n.t('studio.status.editing') : operation === 'image_upscale' ? i18n.t('studio.status.upscaling') : i18n.t('studio.status.generating'));

const producedCount = (task: StudioTaskSummary): number => {
    if (task.imageUnavailable) return 0;
    return task.outputProgress?.saved ?? task.outputs.filter((output) => output.type === 'produced').length;
};

const retryableOutputCount = (task: StudioTaskSummary): number => {
    if (task.imageUnavailable) return 0;
    const progress = task.outputProgress;
    return progress === null ? task.outputs.filter((output) => output.type === 'failed' || output.type === 'unproduced').length : progress.total - progress.saved - progress.blocked;
};

const completedStatus = (task: StudioTaskSummary): StudioStatus => {
    if (task.imageUnavailable) return status('completed', 'success');
    const produced = task.outputs.filter((output) => output.type === 'produced');
    if (produced.some((output) => output.type === 'produced' && output.publication === 'uncertain')) return status('uncertain', 'warning');
    if (produced.some((output) => output.type === 'produced' && output.availability === 'missing')) return status('unavailable', 'warning');
    return status('completed', 'success');
};

const isTaskRunning = (task: StudioTaskSummary | null): boolean => task !== null && (task.status === 'working' || task.status === 'processing');

const presentTaskStatus = (task: StudioTaskSummary): StudioStatus => {
    if (task.imageUnavailable) return status('unreadable', 'neutral');
    if (task.status === 'completed') return completedStatus(task);
    if (task.status === 'failed') {
        if (task.errorType === 'interrupted') return status('interrupted', 'error');
        if (producedCount(task) > 0) return status('partial', 'warning');
        if (task.publicError?.code === 'image_content_filtered') return status('blocked', 'error');
        return status('failed', 'error');
    }
    if (isCancelledTaskStatus(task.status)) return status('cancelled', 'neutral');
    if (task.cancellationRequestedAtMs !== null) return { ...status('cancelling', 'warning'), phase: i18n.t('studio.status.cancelling') };
    if (task.status === 'dispatched') return { ...status('starting', 'blue'), phase: i18n.t('studio.status.startingPhase') };
    if (isTaskRunning(task)) return { key: 'running', label: runningLabel(task.operation), tone: 'blue', phase: runningLabel(task.operation) };
    return { ...status('queued', 'neutral'), phase: i18n.t('studio.status.queuedPhase') };
};

const presentJobStatus = (job: StudioJob): StudioStatus => {
    const local = job.local;
    const failure = submissionFailure(job);
    if (failure !== null) return { ...status('rejected', 'error'), label: failure.code === 'unknown' ? i18n.t('studio.status.unconfirmed') : i18n.t('studio.status.rejected') };
    if (job.task === null && job.recoveryFailed) return status('unknown', 'warning');
    if (local?.phase === 'checking') return { ...status('checking', 'warning'), phase: i18n.t('studio.status.checking') };
    if (local?.phase === 'submitting' || (job.task === null && local !== null)) return { ...status('submitting', 'neutral'), phase: i18n.t('studio.status.submitting') };
    if (job.task === null) return status('unknown', 'neutral');
    if (!isTaskTerminal(job.task) && isCancellationPending(job)) return status('cancelling', 'warning', i18n.t('studio.status.cancelling'));
    return presentTaskStatus(job.task);
};

const ACTIVE_BATCH_PRIORITY: readonly StudioStatusKey[] = ['running', 'starting', 'cancelling', 'checking', 'submitting', 'queued'];
const SETTLED_BATCH_PRIORITY: readonly StudioStatusKey[] = ['unreadable', 'rejected', 'unknown', 'interrupted', 'failed', 'blocked', 'partial', 'uncertain', 'unavailable', 'cancelled'];

const presentBatchStatus = (jobs: readonly StudioJob[]): StudioStatus => {
    const statuses = jobs.map(presentJobStatus);
    const [first] = statuses;
    if (first === undefined) return status('unknown', 'neutral');
    if (statuses.length === 1) return first;
    const pick = (keys: readonly StudioStatusKey[]): StudioStatus | null => keys.reduce<StudioStatus | null>((found, key) => found ?? statuses.find((candidate) => candidate.key === key) ?? null, null);
    const active = pick(ACTIVE_BATCH_PRIORITY);
    if (active !== null) return active;
    const settled = pick(SETTLED_BATCH_PRIORITY);
    if (settled === null) return first;
    const produced = statuses.some((candidate) => candidate.key === 'completed' || candidate.key === 'partial' || candidate.key === 'uncertain' || candidate.key === 'unavailable');
    return produced && settled.tone === 'error' ? status('partial', 'warning') : settled;
};

const terminalJobAnnouncement = (job: StudioJob): string => {
    const task = job.task;
    if (task === null) return '';
    const status = presentJobStatus(job);
    if (status.key === 'cancelled') return i18n.t('studio.announce.cancelled');
    const ready = producedCount(task);
    if (status.key === 'completed') return i18n.plural('studio.announce.ready', ready, { count: i18n.formatNumber(ready) });
    return `${status.label}: ${task.publicError?.message ?? ''}`.trim();
};

const errorCopy = (error: StudioFailure | null): { title: string; action: string } => {
    const failure = { parameter: error?.parameter ?? null, details: error?.details ?? null };
    const reason = readApiErrorDetail(failure, 'reason');
    if (failure.parameter === 'noise_percent') {
        return {
            title: i18n.t('studio.advanced.noise'),
            action: reason === 'image_output_isolated' ? (error?.code === 'payload_too_large' ? i18n.t('studio.errors.noiseSize') : i18n.t('studio.errors.noiseFormat')) : i18n.t('studio.errors.noiseRange')
        };
    }
    if (failure.parameter === 'delivery_format' && reason === 'image_output_isolated') {
        return {
            title: i18n.t('studio.errors.genericTitle'),
            action: error?.code === 'payload_too_large' ? i18n.t('studio.errors.deliverySize') : i18n.t('studio.errors.deliveryFormat')
        };
    }
    const key = error === null ? undefined : (REASON_KEYS[typeof reason === 'string' ? reason : error.code] ?? CODE_KEYS[error.code]);
    const title = key === undefined ? i18n.t('studio.errors.genericTitle') : ERROR_COPY[key].title();
    const fallback = error?.message && error.code !== 'unmapped' ? error.message : i18n.t('studio.errors.genericAction');
    const action = resolveImageErrorMessage(failure) ?? (key === undefined ? null : ERROR_COPY[key].action()) ?? resolveOperationCauseMessage(error?.code ?? null, failure) ?? fallback;
    return { title, action };
};

const studioFailureFromApiError = (error: APIError): StudioFailure => {
    const details = readApiErrorMetadataPath(error, ['payload', 'error', 'details']);
    return { code: error.code ?? 'unknown_error', message: error.message, parameter: readApiErrorParameter(error), details: isJsonObject(details) ? details : null };
};

const isJobActive = (job: StudioJob): boolean => (job.local?.phase ?? null) !== null || (job.task !== null && !isTaskTerminal(job.task));

export { definitiveSubmissionFailure, errorCopy, isJobActive, studioFailureFromApiError, isTaskTerminal, presentBatchStatus, presentJobStatus, producedCount, retryableOutputCount, submissionFailure, terminalJobAnnouncement, TONE_CLASS, UPSCALER_UNAVAILABLE_REASON };
export type { StudioStatus, StudioStatusKey, StudioTone };
