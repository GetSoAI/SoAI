/* SoAI - Studio history grouping, filtering and labels [frontend/assets/ts/pages/studio/mappers/historyPresentationDomain.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { i18n } from '@core/i18n/index.ts';
import type { StudioCatalog } from '@pages/studio/contracts/catalogDomain.ts';
import type { StudioHistoryFilters, StudioHistoryState, StudioJob } from '@pages/studio/contracts/sessionDomain.ts';
import { firstProducedIndex, jobCount, jobMeta, jobOutputs, outputSize } from '@pages/studio/mappers/jobPresentationDomain.ts';
import { isTaskTerminal } from '@pages/studio/mappers/jobStatusDomain.ts';

type StudioHistoryFilterField = keyof StudioHistoryFilters;

interface StudioHistoryGroup {
    readonly key: string;
    readonly label: string;
    readonly daily: boolean;
}

const DAY_MS = 86_400_000;
const WEEK_DAYS = 7;
const HISTORY_STACK_LAYERS = 2;
const HISTORY_FILTER_FIELDS: readonly StudioHistoryFilterField[] = ['operation', 'status', 'source'];

const historyFilterOptions = (field: StudioHistoryFilterField): readonly (readonly [string, string])[] => {
    if (field === 'operation')
        return [
            ['', i18n.t('studio.history.allOperations')],
            ['image_generation', i18n.t('studio.mode.create')],
            ['image_edit', i18n.t('studio.mode.edit')],
            ['image_upscale', i18n.t('studio.mode.upscale')]
        ];
    if (field === 'status')
        return [
            ['', i18n.t('studio.history.allStatuses')],
            ['active', i18n.t('studio.history.inProgress')],
            ['completed', i18n.t('studio.status.completed')],
            ['failed', i18n.t('studio.status.failed')],
            ['cancelled', i18n.t('studio.status.cancelled')]
        ];
    return [
        ['', i18n.t('studio.history.allSources')],
        ['studio', i18n.t('studio.title')],
        ['chat', i18n.t('studio.job.fromChat')]
    ];
};

const historyFilterLabel = (field: StudioHistoryFilterField): string => (field === 'operation' ? i18n.t('studio.history.operationFilter') : field === 'status' ? i18n.t('studio.history.statusFilter') : i18n.t('studio.history.sourceFilter'));

const isHistoryFilterField = (value: string): value is StudioHistoryFilterField => HISTORY_FILTER_FIELDS.some((field) => field === value);

const hasHistoryFilters = (filters: StudioHistoryFilters): boolean => HISTORY_FILTER_FIELDS.some((field) => filters[field] !== '');

const startOfDay = (ms: number): number => {
    const date = new Date(ms);
    date.setHours(0, 0, 0, 0);
    return date.getTime();
};

const historyGroup = (createdAtMs: number, nowMs: number): StudioHistoryGroup => {
    const days = Math.round((startOfDay(nowMs) - startOfDay(createdAtMs)) / DAY_MS);
    const date = new Date(createdAtMs);
    if (days <= 0) return { key: 'day:0', label: i18n.t('common.today'), daily: true };
    if (days === 1) return { key: 'day:1', label: i18n.t('common.yesterday'), daily: true };
    if (days < WEEK_DAYS) return { key: `day:${String(days)}`, label: i18n.formatDate(date, { weekday: 'long' }), daily: true };
    const sameYear = date.getFullYear() === new Date(nowMs).getFullYear();
    return { key: `month:${String(date.getFullYear())}-${String(date.getMonth())}`, label: i18n.formatDate(date, sameYear ? { month: 'long' } : { month: 'long', year: 'numeric' }), daily: false };
};

const historyTime = (createdAtMs: number, nowMs: number): string => i18n.formatDate(new Date(createdAtMs), historyGroup(createdAtMs, nowMs).daily ? { hour: '2-digit', minute: '2-digit' } : { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' });

const historyImageCount = (job: StudioJob): number => {
    const task = job.task;
    if (task === null || task.imageUnavailable) return 0;
    return task.outputProgress?.saved ?? task.outputs.filter((output) => output.type === 'produced' && output.availability !== 'missing').length;
};

const historyStackSize = (job: StudioJob): number => (isTaskTerminal(job.task) ? historyImageCount(job) : jobCount(job));

const historyStackDepth = (job: StudioJob): number => Math.min(historyStackSize(job), HISTORY_STACK_LAYERS + 1);

const historyThumbAspect = (job: StudioJob): string => {
    const { width, height } = outputSize(job, firstProducedIndex(job) ?? 0);
    return (width / height).toFixed(4);
};

const historyMeta = (job: StudioJob, catalog: StudioCatalog | null): string => jobMeta(job, catalog, jobCount(job) < 2);

const historyImagesLabel = (count: number): string => i18n.plural('studio.history.images', count, { count: i18n.formatNumber(count) });

const historyStackIndices = (job: StudioJob): number[] => {
    const outputs = jobOutputs(job);
    const known = new Set(outputs.map((output) => output.index));
    const indices = outputs.filter((output) => output.type === 'produced' && output.publication === 'saved' && output.availability !== 'missing' && output.availability !== 'replaced').map((output) => output.index);
    const progress = job.task === null || job.task.imageUnavailable ? null : job.task.outputProgress;
    if (progress === null || progress.failed > 0 || progress.blocked > 0) return indices;
    const archived = Array.from({ length: Math.min(progress.saved, HISTORY_STACK_LAYERS + 1) }, (_image, index) => index).filter((index) => !known.has(index));
    return [...archived, ...indices].sort((left, right) => left - right);
};

const hasHistoryImage = (job: StudioJob): boolean => firstProducedIndex(job) !== null;

const historySummary = (history: StudioHistoryState, findJob: (id: string) => StudioJob | null): string => {
    if (history.ids.length === 0) return '';
    const images = history.ids.reduce((sum, id) => {
        const job = findJob(id);
        return sum + (job === null ? 0 : historyImageCount(job));
    }, 0);
    const jobs = history.shownQuery !== '' ? i18n.plural('studio.history.matches', history.ids.length, { count: i18n.formatNumber(history.ids.length) }) : i18n.plural('studio.history.jobs', history.ids.length, { count: i18n.formatNumber(history.ids.length) });
    return `${jobs} · ${historyImagesLabel(images)}`;
};

export { historySummary, HISTORY_FILTER_FIELDS, hasHistoryFilters, hasHistoryImage, historyFilterLabel, historyFilterOptions, historyGroup, historyImageCount, historyImagesLabel, historyMeta, historyStackDepth, historyStackIndices, historyStackSize, HISTORY_STACK_LAYERS, historyThumbAspect, historyTime, isHistoryFilterField };
export type { StudioHistoryFilterField, StudioHistoryGroup };
