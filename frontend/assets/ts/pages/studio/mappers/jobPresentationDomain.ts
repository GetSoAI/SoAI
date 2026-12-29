/* SoAI - Studio job card text and output tile states [frontend/assets/ts/pages/studio/mappers/jobPresentationDomain.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { isCancelledTaskStatus, isTerminalTaskStatus } from '@core/tasks/operationPayloads.ts';
import type { StudioOperation, StudioOutput, StudioTaskDetail } from '@core/api/contracts/studioContracts.ts';
import { i18n } from '@core/i18n/index.ts';
import { formatDateTimeMinute } from '@core/primitives/dateTime.ts';
import { formatWholeDurationFromMs } from '@core/primitives/duration.ts';
import { isFiniteNumber } from '@core/typeGuards.ts';
import { isJsonObject, type JsonObject, type JsonValue } from '@core/types/jsonValues.ts';
import type { IconName } from '@core/ui/icons/iconRegistry.generated.ts';
import type { StudioCatalog } from '@pages/studio/contracts/catalogDomain.ts';
import type { StudioJob, StudioSessionState } from '@pages/studio/contracts/sessionDomain.ts';
import { displayModel } from '@pages/studio/mappers/catalogDomain.ts';
import { formatDimensions } from '@pages/studio/mappers/geometryDomain.ts';
import { definitiveSubmissionFailure, errorCopy, isTaskTerminal, presentJobStatus } from '@pages/studio/mappers/jobStatusDomain.ts';

import { isCancellationPending } from '@pages/studio/state/jobCancellationDomain.ts';
import { removedResultImages } from '@pages/studio/state/resultImagePlacementDomain.ts';
import { retainedResultOutput } from '@pages/studio/state/resultOutputRecordsDomain.ts';

const OUTPUT_PAGE_SIZE = 20;
const FALLBACK_EDGE = 512;
const MODEL_HASH_SUFFIX = /-[0-9a-f]{16}$/u;

type StudioTileState = { key: string; kind: 'pending'; text: string; knownPending: boolean } | { key: string; kind: 'notice'; icon: IconName; text: string; detail: string } | { key: 'rejected'; kind: 'rejected'; title: string; action: string } | { key: 'ready'; kind: 'ready'; output: Extract<StudioOutput, { type: 'produced' }> };

const jobOperation = (job: StudioJob): StudioOperation => (job.task !== null && !job.task.imageUnavailable ? job.task.operation : (job.local?.operation ?? 'image_generation'));

const jobCount = (job: StudioJob): number => (job.task !== null && !job.task.imageUnavailable ? (job.task.outputProgress?.total ?? job.task.outputCount) : (job.local?.count ?? 1));

const jobOutputs = (job: StudioJob): readonly StudioOutput[] => job.pagedOutputs ?? (job.task !== null && !job.task.imageUnavailable ? job.task.outputs : []);

const outputAt = (job: StudioJob, index: number): StudioOutput | null => jobOutputs(job).find((output) => output.index === index) ?? (job.task?.imageUnavailable === false && job.task.outputProgress !== null && (job.pagedOutputs === null || index <= job.outputAfter || index > job.outputAfter + OUTPUT_PAGE_SIZE) ? retainedResultOutput(job, index) : null);

const followUpChild = (state: StudioSessionState, output: StudioOutput): StudioJob | undefined => {
    const taskId = output.type === 'produced' ? output.followUp?.taskId : null;
    const child = taskId == null ? undefined : state.jobs.get(taskId);
    return child?.taskId === taskId ? child : undefined;
};

const isFollowUpDelivered = (state: StudioSessionState, output: StudioOutput): boolean => {
    if (output.type !== 'produced' || output.followUp === null || output.followUp.state !== 'admitted') return false;
    if (output.followUp.delivered) return true;
    return followUpChild(state, output)?.task?.status === 'completed';
};

const isDetachedResult = (state: StudioSessionState, job: StudioJob, index: number): boolean => removedResultImages(state, job.key).get(index) != null;

const isSupersededOriginal = (state: StudioSessionState, job: StudioJob, index: number): boolean => {
    if (state.preferences.showUpscaleOriginals || isDetachedResult(state, job, index)) return false;
    const output = outputAt(job, index);
    if (output === null) return false;
    const child = followUpChild(state, output);
    return isFollowUpDelivered(state, output) || (child !== undefined && !isTaskTerminal(child.task) && state.stage.some((batch) => batch.jobs.includes(child.key)));
};

const isDeletionActive = (job: StudioJob): boolean => {
    const phase = job.task?.deletion?.phase;
    return phase === 'pending' || phase === 'cancelling' || phase === 'cleaning';
};

const areFilesAccessible = (job: StudioJob): boolean => job.task?.filesAccessible !== false;

const availableSavedOutput = (job: StudioJob, index: number): Extract<StudioOutput, { type: 'produced' }> | null => {
    const output = outputAt(job, index);
    return !isDeletionActive(job) && areFilesAccessible(job) && output?.type === 'produced' && output.publication === 'saved' && output.availability === 'available' ? output : null;
};

const isStudioOutputAvailableForHandoff = (job: StudioJob, index: number): boolean => availableSavedOutput(job, index)?.workspacePath != null;

const canResolveStudioOutputForHandoff = (job: StudioJob, index: number): boolean => {
    const output = availableSavedOutput(job, index);
    return output !== null && (output.workspacePath !== null || job.detail === null);
};

const canCompareStudioOutput = (job: StudioJob, index: number): boolean => {
    const operation = jobOperation(job);
    return availableSavedOutput(job, index) !== null && (operation === 'image_edit' || (operation === 'image_upscale' && job.detail?.comparisonSourceAvailable !== false));
};

const requested = (job: StudioJob): JsonObject | null => job.detail?.requested ?? null;

const sourceTaskId = (detail: StudioTaskDetail | null): string | null => {
    const source = detail?.provenance?.['source_output'];
    return isJsonObject(source) && typeof source['task_id'] === 'string' ? source['task_id'] : null;
};

const requestedString = (job: StudioJob, key: string): string | null => {
    const value = requested(job)?.[key];
    return typeof value === 'string' && value.trim() !== '' ? value : null;
};

const geometryOf = (value: JsonValue | undefined): { width: number; height: number } | null => {
    if (!isJsonObject(value)) return null;
    const width = value['width'];
    const height = value['height'];
    return typeof width === 'number' && typeof height === 'number' ? { width, height } : null;
};

const requestedTarget = (job: StudioJob): { width: number; height: number } | null => geometryOf(requested(job)?.['target']);

const requestedDelivery = (job: StudioJob): { width: number; height: number } | null => {
    const local = job.local?.request;
    const followUp = requested(job)?.['follow_up_upscale'];
    const target = isJsonObject(followUp) ? geometryOf(followUp['output_size']) : null;
    if (local !== undefined) return local.operation === 'image_upscale' ? local.target : (local.followUpUpscale?.outputSize ?? local.outputSize ?? target ?? geometryOf(requested(job)?.['output_size']));
    return requestedTarget(job) ?? target ?? geometryOf(requested(job)?.['output_size']);
};

const resolvedNumber = (job: StudioJob, key: string): number | null => {
    const value = job.detail?.resolvedParameters?.[key];
    return typeof value === 'number' ? value : null;
};

const originalTranslatedPrompt = (job: StudioJob, field: 'positive_item_id' | 'negative_item_id'): string | null => {
    const translation = job.detail?.provenance?.['translation'];
    const item = isJsonObject(translation) ? translation[field] : null;
    return isJsonObject(item) && typeof item['original_text'] === 'string' ? item['original_text'] : null;
};

const jobPrompt = (job: StudioJob): string | null => job.local?.prompt ?? originalTranslatedPrompt(job, 'positive_item_id') ?? requestedString(job, 'prompt') ?? (job.task !== null && !job.task.imageUnavailable ? job.task.prompt : null);

const operationTitle = (operation: StudioOperation): string => (operation === 'image_edit' ? i18n.t('studio.mode.edit') : operation === 'image_upscale' ? i18n.t('studio.mode.upscale') : i18n.t('studio.mode.create'));

const jobTitle = (job: StudioJob): string => {
    if (job.task?.title) return job.task.title;
    if (job.task?.imageUnavailable) return i18n.t('studio.job.unavailableTitle');
    const prompt = jobPrompt(job);
    if (prompt !== null && prompt !== '') return prompt;
    if (jobOperation(job) === 'image_upscale') {
        const produced = jobOutputs(job).find((output) => output.type === 'produced');
        const target = requestedTarget(job) ?? (job.local?.width && job.local.height ? { width: job.local.width, height: job.local.height } : null) ?? (produced?.type === 'produced' ? { width: produced.width, height: produced.height } : null);
        return target === null ? operationTitle('image_upscale') : i18n.t('studio.job.upscaleTitle', { size: formatDimensions(target.width, target.height) });
    }
    return job.taskId !== null && job.detail === null ? '' : operationTitle(jobOperation(job));
};

const modelName = (catalog: StudioCatalog | null, id: string | null): string => {
    if (id === null || id === '') return '';
    const model = catalog?.models.find((entry) => entry.id === id) ?? catalog?.unavailable.find((entry) => entry.id === id) ?? null;
    if (model !== null) return model.display.title;
    return displayModel(id.replace(MODEL_HASH_SUFFIX, ''), 'model').title;
};

const jobModelLabel = (job: StudioJob, catalog: StudioCatalog | null): string | null => {
    const requestedModel = job.task !== null && !job.task.imageUnavailable ? job.task.model : (job.local?.modelId ?? null);
    if (requestedModel === null) return null;
    const running = job.task !== null && (isTaskTerminal(job.task) || job.task.status === 'working' || job.task.status === 'dispatched');
    const executed = running ? (job.detail?.executedModel ?? null) : null;
    const pool = catalog?.models.find((model) => model.id === requestedModel)?.type === 'pool';
    return pool && executed !== null ? `${modelName(catalog, requestedModel)} → ${modelName(catalog, executed)}` : modelName(catalog, requestedModel);
};

const isChatJob = (job: StudioJob): boolean => job.task?.origin.type === 'chat' || job.local?.fromChat === true;

const jobSavedCount = (job: StudioJob): number | null => (job.task !== null && !job.task.imageUnavailable ? (job.task.outputProgress?.saved ?? null) : null);

const savedProgressLabel = (saved: number, total: number): string => i18n.t('studio.job.savedProgress', { saved: i18n.formatNumber(saved), total: i18n.formatNumber(total) });

const jobMeta = (job: StudioJob, catalog: StudioCatalog | null, showCount = true): string => {
    if (job.task?.imageUnavailable) return i18n.t('studio.job.recordUnavailable');
    const operation = jobOperation(job);
    const count = jobCount(job);
    const factor = job.local?.factor;
    const operationLabel = operationTitle(operation);
    const summary = operation === 'image_upscale' ? (isFiniteNumber(factor) && factor > 0 ? i18n.t('studio.job.upscaleMeta', { factor: i18n.formatNumber(factor) }) : operationLabel) : !showCount ? operationLabel : i18n.plural('studio.job.imagesMeta', count, { operation: operationLabel, count: i18n.formatNumber(count) });
    const parts = [summary];
    const model = jobModelLabel(job, catalog);
    if (model !== null) parts.push(model);
    if (isChatJob(job)) parts.push(i18n.t('studio.job.fromChat'));
    const saved = jobSavedCount(job);
    if (saved !== null && (saved < count || (showCount && count > 1))) parts.push(savedProgressLabel(saved, count));
    return parts.join(' · ');
};

const jobStartedAt = (job: StudioJob, nowMs: number): number => job.local?.submittedAt ?? job.task?.createdAtMs ?? nowMs;

const jobSettledAt = (job: StudioJob): number | null => {
    if (job.local !== null) return job.local.settledAt;
    return isTaskTerminal(job.task) ? (job.task?.completedAtMs ?? null) : null;
};

const jobTime = (job: StudioJob, nowMs: number): string => {
    const started = jobStartedAt(job, nowMs);
    const settled = jobSettledAt(job);
    if (settled === null && isTaskTerminal(job.task)) return formatDateTimeMinute(started);
    return formatWholeDurationFromMs((settled ?? nowMs) - started);
};

const outputIndices = (job: StudioJob): readonly number[] => {
    const task = job.task;
    if (task !== null && !task.imageUnavailable && task.outputProgress !== null) {
        const start = job.outputAfter + 1;
        return Array.from({ length: Math.max(0, Math.min(task.outputProgress.total, start + OUTPUT_PAGE_SIZE) - start) }, (_slot, offset) => start + offset);
    }
    if (task?.imageUnavailable) return [];
    return Array.from({ length: Math.min(jobCount(job), OUTPUT_PAGE_SIZE) }, (_slot, index) => index);
};

const outputSize = (job: StudioJob, index: number, pending = false): { width: number; height: number } => {
    const output = outputAt(job, index);
    const target = pending || output?.type !== 'produced' ? requestedDelivery(job) : null;
    if (target !== null) return target;
    if (output?.type === 'produced') return { width: output.width, height: output.height };
    if (job.local?.width && job.local.height) return { width: job.local.width, height: job.local.height };
    return { width: resolvedNumber(job, 'width') ?? FALLBACK_EDGE, height: resolvedNumber(job, 'height') ?? FALLBACK_EDGE };
};

const notice = (key: string, iconName: IconName, text: string, detail = ''): StudioTileState => ({ key, kind: 'notice', icon: iconName, text, detail });

const tileState = (job: StudioJob, index: number, state: StudioSessionState): StudioTileState => {
    const rejection = definitiveSubmissionFailure(job);
    if (rejection !== null) return { key: 'rejected', kind: 'rejected', ...errorCopy(rejection) };
    const output = outputAt(job, index);
    const cancelled = job.task?.status === 'cancelled' || job.task?.status === 'canceled';
    const paginated = job.task?.imageUnavailable === false && job.task.outputProgress !== null;
    const pageCoversIndex = job.pagedOutputs !== null && index > job.outputAfter && index <= (job.nextOutput ?? job.outputAfter + OUTPUT_PAGE_SIZE);
    if ((output === null || output.type === 'pending') && job.inferenceProgress?.outputIndex === index && job.inferenceProgress.converting === true && job.task !== null && !isTaskTerminal(job.task) && job.task.cancellationRequestedAtMs === null && !isCancellationPending(job)) return { key: 'pending:converting', kind: 'pending', text: i18n.t('studio.tile.converting'), knownPending: true };
    if (output === null && paginated && !pageCoversIndex) return { key: 'pending:loading', kind: 'pending', text: i18n.t('common.loading'), knownPending: false };
    if (output === null || output.type === 'pending') {
        if (job.task !== null && isTaskTerminal(job.task)) return notice('unproduced', cancelled ? 'stop' : 'warning', cancelled ? i18n.t('studio.tile.cancelled') : i18n.t('studio.tile.notCreated'));
        const phase = presentJobStatus(job).phase || i18n.t('studio.tile.waiting');
        return { key: `pending:${phase}`, kind: 'pending', text: phase, knownPending: output?.type === 'pending' || (paginated && pageCoversIndex) };
    }
    if (output.type === 'blocked') return notice('blocked', 'eye-closed', i18n.t('studio.tile.blocked'));
    if (output.type === 'failed') {
        const copy = errorCopy(output.error);
        return notice(`failed:${output.error.code}`, 'warning', copy.title, copy.action);
    }
    if (output.type === 'unproduced' && cancelled) {
        return notice('cancelled', 'stop', i18n.t('studio.tile.cancelled'));
    }
    if (output.type === 'unproduced') return output.attempt === 'unconfirmed' ? notice('unconfirmed', 'hourglass', i18n.t('studio.tile.mayExist'), i18n.t('studio.tile.mayExistDetail')) : notice('not-started', 'warning', i18n.t('studio.tile.notStarted'));
    if (output.publication === 'uncertain') return notice('uncertain', 'hourglass', i18n.t('studio.tile.uncertain'), i18n.t('studio.tile.uncertainDetail'));
    if (output.availability === 'missing') return notice('missing', 'folder', i18n.t('studio.tile.missing'), formatDimensions(output.width, output.height));
    if (output.availability === 'replaced') return notice('replaced', 'replace', i18n.t('studio.tile.replaced'), i18n.t('studio.tile.replacedDetail'));
    if (!state.preferences.showUpscaleOriginals && output.followUp !== null && output.followUp.state !== 'failed') {
        const child = followUpChild(state, output);
        const status = child?.task?.status ?? output.followUp.childStatus;
        if (output.followUp.state === 'cancelled' || isCancelledTaskStatus(status)) return notice('upscale-cancelled', 'stop', i18n.t('studio.followUp.cancelled'));
        if (!isDetachedResult(state, job, index) && (!isTerminalTaskStatus(status) || status === 'completed')) {
            return { key: 'pending:upscale', kind: 'pending', text: i18n.t('studio.tile.waiting'), knownPending: false };
        }
    }
    return { key: 'ready', kind: 'ready', output };
};

const isRemovableTile = (job: StudioJob, tile: StudioTileState): boolean => tile.kind === 'ready' || (tile.kind === 'notice' && isTaskTerminal(job.task));

const isVisibleResultImage = (state: StudioSessionState, job: StudioJob, index: number): boolean => !isSupersededOriginal(state, job, index) && tileState(job, index, state).kind === 'ready';

const compactOutputs = (job: StudioJob): boolean => ((job.local?.error ?? null) !== null && job.task === null) || (job.task !== null && isTaskTerminal(job.task) && !jobOutputs(job).some((output) => output.type === 'produced'));

const isDeletable = (job: StudioJob): boolean => job.taskId !== null && job.task !== null && !isDeletionActive(job);

const isCancellable = (job: StudioJob): boolean => job.task !== null && !isTaskTerminal(job.task) && job.task.cancellationRequestedAtMs === null && !isCancellationPending(job) && !isDeletionActive(job);

const isRenamable = (job: StudioJob): boolean => {
    const task = job.task;
    if (job.taskId === null || task === null || task.imageUnavailable || isDeletionActive(job) || task.status === 'failed' || task.status === 'error') return false;
    return task.status === 'cancelled' || task.status === 'canceled' || (task.publicError === null && task.errorType === null);
};

const firstProducedOutput = (job: StudioJob): Extract<StudioOutput, { type: 'produced' }> | null => jobOutputs(job).find((output): output is Extract<StudioOutput, { type: 'produced' }> => output.type === 'produced' && output.availability !== 'missing' && output.availability !== 'replaced') ?? null;
const firstProducedIndex = (job: StudioJob): number | null => firstProducedOutput(job)?.index ?? null;
const singleProducedIndex = (job: StudioJob): number | null => {
    if ((jobSavedCount(job) ?? jobCount(job)) !== 1) return null;
    const viewable = jobOutputs(job).filter((output) => output.type === 'produced' && output.availability !== 'missing' && output.availability !== 'replaced');
    return viewable.length === 1 ? (viewable[0]?.index ?? null) : null;
};

export { areFilesAccessible, canCompareStudioOutput, canResolveStudioOutputForHandoff, compactOutputs, firstProducedIndex, firstProducedOutput, isCancellable, isChatJob, isDeletable, isDeletionActive, isRemovableTile, isRenamable, isStudioOutputAvailableForHandoff, isSupersededOriginal, isVisibleResultImage, jobCount, jobMeta, jobModelLabel, jobOperation, jobOutputs, jobPrompt, jobSavedCount, jobSettledAt, jobStartedAt, jobTime, jobTitle, modelName, operationTitle, originalTranslatedPrompt, OUTPUT_PAGE_SIZE, outputAt, outputIndices, outputSize, requestedTarget, savedProgressLabel, singleProducedIndex, sourceTaskId, tileState };
export type { StudioTileState };
