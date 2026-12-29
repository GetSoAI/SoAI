/* SoAI - Studio job metadata sections [frontend/assets/ts/pages/studio/rendering/jobDetailsWidget.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import type { StudioOutput, StudioTaskDetail } from '@core/api/contracts/studioContracts.ts';
import { i18n } from '@core/i18n/index.ts';
import { formatBytes } from '@core/primitives/byteSize.ts';
import { formatDateTime } from '@core/primitives/dateTime.ts';
import { formatCompactDurationFromMs } from '@core/primitives/duration.ts';
import type { TrustedHtml } from '@core/security/public.ts';
import { EMPTY_UI_HTML, joinUiHtml, uiAttributes, uiHtml } from '@core/security/uiHtml.ts';
import { isStudioDeliveryFormat } from '@core/studio/deliveryEncoding.ts';
import { isJsonObject, type JsonObject, type JsonValue } from '@core/types/jsonValues.ts';
import type { StudioCatalog } from '@pages/studio/contracts/catalogDomain.ts';
import type { StudioJob } from '@pages/studio/contracts/sessionDomain.ts';
import { formatDimensions, validDimensions } from '@pages/studio/mappers/geometryDomain.ts';
import { jobOutputs, jobPrompt, jobTitle, modelName, operationTitle, originalTranslatedPrompt, savedProgressLabel } from '@pages/studio/mappers/jobPresentationDomain.ts';
import { errorCopy, presentBatchStatus, presentJobStatus } from '@pages/studio/mappers/jobStatusDomain.ts';

interface StudioDetailsEntry {
    readonly job: StudioJob;
    readonly detail: StudioTaskDetail;
}

type MetadataStatus = Pick<ReturnType<typeof presentJobStatus>, 'label' | 'tone'>;
type MetadataField = readonly [label: string, value: string | MetadataStatus | null, fullWidth?: boolean];

const valueClass = (value: string | MetadataStatus): string => {
    const base = 'message-info-value u-text-pre';
    if (typeof value === 'string' || value.tone === 'neutral' || value.tone === 'blue') return base;
    return `${base} message-info-value--${value.tone}`;
};

const section = (title: string, fields: readonly MetadataField[]): TrustedHtml => {
    const rows = fields.flatMap(([label, value, fullWidth]) => (value === null || value === '' ? [] : [uiHtml`<div class="message-info-row" ${uiAttributes({ 'data-metadata-full-width': fullWidth === true })}><dt class="message-info-label">${label}</dt><dd class="${valueClass(value)}" dir="auto">${typeof value === 'string' ? value : value.label}</dd></div>`]));
    if (rows.length === 0) return EMPTY_UI_HTML;
    return uiHtml`<section class="message-info-section"><h4 class="message-info-section-title" dir="auto">${title}</h4><dl class="message-info-grid">${joinUiHtml(rows)}</dl></section>`;
};

const numberLabel = (value: JsonValue | undefined): string | null => (typeof value === 'number' && Number.isFinite(value) ? i18n.formatNumber(value, { maximumFractionDigits: 4 }) : null);

const textLabel = (value: JsonValue | undefined): string | null => (typeof value === 'string' && value.trim() !== '' ? value : null);

const sizeLabel = (value: JsonValue | undefined): string | null => {
    if (!isJsonObject(value)) return null;
    const width = value['width'];
    const height = value['height'];
    if (typeof width !== 'number' || typeof height !== 'number' || !validDimensions({ width, height })) return null;
    return formatDimensions(width, height);
};

const pathLabel = (value: JsonValue | undefined): string | null => (isJsonObject(value) ? textLabel(value['workspace_path']) : null);

const parameterFields = (parameters: JsonObject | null): readonly MetadataField[] => {
    if (parameters === null) return [];
    return [
        [i18n.t('studio.advanced.stepsLabel'), numberLabel(parameters['num_inference_steps'])],
        [i18n.t('studio.advanced.guidanceLabel'), numberLabel(parameters['guidance_scale'])],
        [i18n.t('studio.advanced.strengthLabel'), numberLabel(parameters['strength'])],
        [i18n.t('studio.seed.label'), textLabel(parameters['image_seed']) ?? numberLabel(parameters['image_seed'])],
        [i18n.t('studio.size.label'), sizeLabel(parameters)]
    ];
};

const requestedFields = (job: StudioJob, detail: StudioTaskDetail, readFiles: boolean): readonly MetadataField[] => {
    const request = detail.requested;
    if (request === null) return detail.imageUnavailable ? [] : [[i18n.t('studio.prompt.label'), jobPrompt(job), true]];
    const parameters = isJsonObject(request['parameters']) ? request['parameters'] : {};
    const overrides = isJsonObject(request['overrides']) ? request['overrides'] : {};
    const effectiveRequest = { ...parameters, ...overrides };
    const references = request['references'];
    const paths = Array.isArray(references) ? references.map(pathLabel).filter((path): path is string => path !== null) : [];
    const format = request['delivery_format'];
    return [[i18n.t('studio.prompt.label'), jobPrompt(job), true], [i18n.t('studio.advanced.negativeLabel'), originalTranslatedPrompt(job, 'negative_item_id') ?? textLabel(effectiveRequest['negative_prompt']), true], ...parameterFields(effectiveRequest), [i18n.t('studio.output.label'), sizeLabel(request['output_size'] ?? request['target'])], [i18n.t('studio.configuration.outputFormat'), isStudioDeliveryFormat(format) && format !== 'default' ? format.toUpperCase() : null], [i18n.t('studio.configuration.outputQuality'), numberLabel(request['delivery_quality'])], [i18n.t('studio.advanced.noise'), typeof request['noise_percent'] === 'number' ? i18n.formatNumber(request['noise_percent'] / 100, { style: 'percent' }) : null], [i18n.t('studio.references.labelMultiple'), readFiles ? paths.join('\n') : null, true], [i18n.t('studio.source.label'), readFiles ? pathLabel(request['source']) : null, true], [i18n.t('studio.references.paintMask'), readFiles ? pathLabel(request['mask']) : null, true]];
};

const outputFields = (output: StudioOutput, readFiles: boolean): readonly MetadataField[] => {
    if (output.type === 'failed')
        return [
            [i18n.t('studio.history.statusFilter'), { label: i18n.t('studio.status.failed'), tone: 'error' }],
            [i18n.t('common.error'), errorCopy(output.error).action]
        ];
    if (output.type === 'blocked') return [[i18n.t('studio.history.statusFilter'), { label: i18n.t('studio.status.blocked'), tone: 'error' }]];
    if (output.type !== 'produced') return [];
    const status: MetadataStatus | null = output.availability === 'missing' || output.availability === 'replaced' ? { label: i18n.t('studio.status.unavailable'), tone: 'warning' } : output.publication === 'uncertain' ? { label: i18n.t('studio.status.uncertain'), tone: 'warning' } : output.publication === 'saved' ? { label: i18n.t('studio.status.completed'), tone: 'success' } : null;
    return [
        [i18n.t('studio.history.statusFilter'), status],
        [i18n.t('contentPreview.imageInfo.resolution'), formatDimensions(output.width, output.height)],
        [i18n.t('contentPreview.imageInfo.format'), output.contentType],
        [i18n.t('contentPreview.imageInfo.size'), formatBytes(output.sizeBytes, 1)],
        [i18n.t('studio.seed.label'), output.actualSeed],
        [i18n.t('contentPreview.sourceInfo.path'), readFiles ? output.workspacePath : null, true]
    ];
};

const renderStudioJobDetails = (entries: readonly StudioDetailsEntry[], catalog: StudioCatalog | null, readFiles: boolean): TrustedHtml =>
    joinUiHtml([
        entries.length > 1 ? section(i18n.t('chat.message.infoModal.summaryTitle'), [[i18n.t('studio.history.statusFilter'), presentBatchStatus(entries.map(({ job }) => job))]]) : EMPTY_UI_HTML,
        ...entries.map(({ job, detail }) => {
            const requestedModel = detail.imageUnavailable ? null : detail.model;
            const progress = detail.imageUnavailable ? null : detail.outputProgress;
            const outputs = detail.imageUnavailable ? [] : jobOutputs(job);
            const count = detail.imageUnavailable ? 0 : (progress?.total ?? detail.outputCount);
            const saved = progress?.saved ?? outputs.filter((output) => output.type === 'produced' && output.publication === 'saved').length;
            const title = jobTitle(job);
            const complete = detail.completedAtMs;
            const summary = section(entries.length > 1 && title !== '' && title !== jobPrompt(job) ? title : i18n.t('chat.message.infoModal.summaryTitle'), [
                [i18n.t('contentPreview.sourceInfo.title'), entries.length === 1 ? detail.title : null],
                [i18n.t('studio.history.statusFilter'), presentJobStatus(job)],
                [i18n.t('studio.history.operationFilter'), detail.imageUnavailable ? null : operationTitle(detail.operation)],
                [i18n.t('studio.history.sourceFilter'), detail.origin.type === 'chat' ? i18n.t('studio.job.fromChat') : i18n.t('studio.title')],
                [i18n.t('studio.model.label'), modelName(catalog, requestedModel)],
                [i18n.t('studio.jobDetails.executedModel'), detail.executedModel !== requestedModel ? modelName(catalog, detail.executedModel) : null],
                [i18n.t('studio.count.label'), count > 0 ? savedProgressLabel(saved, count) : null],
                [i18n.t('studio.status.failed'), progress !== null && progress.failed > 0 ? i18n.formatNumber(progress.failed) : null],
                [i18n.t('studio.status.blocked'), progress !== null && progress.blocked > 0 ? i18n.formatNumber(progress.blocked) : null],
                [i18n.t('chat.export.pdf.summary.created'), formatDateTime(detail.createdAtMs)],
                [i18n.t('studio.jobDetails.finished'), complete === null ? null : formatDateTime(complete)],
                [i18n.t('contentPreview.mediaInfo.duration'), complete !== null && complete >= detail.createdAtMs ? formatCompactDurationFromMs(complete - detail.createdAtMs) : null],
                [i18n.t('fileExplorer.labels.task_id'), detail.taskId],
                [i18n.t('common.error'), detail.publicError === null ? detail.publicErrorMessage : errorCopy(detail.publicError).action, true]
            ]);
            return joinUiHtml([summary, section(i18n.t('studio.jobDetails.requestedSettings'), requestedFields(job, detail, readFiles)), section(i18n.t('studio.jobDetails.resolvedSettings'), [...parameterFields(detail.resolvedParameters), [i18n.t('studio.configuration.outputFormat'), detail.effectiveDeliveryFormat && detail.effectiveDeliveryFormat !== 'default' ? detail.effectiveDeliveryFormat.toUpperCase() : null]]), ...outputs.map((output) => section(i18n.t('studio.viewer.position', { index: i18n.formatNumber(output.index + 1), count: i18n.formatNumber(count) }), outputFields(output, readFiles)))]);
        })
    ]);

export { renderStudioJobDetails };
