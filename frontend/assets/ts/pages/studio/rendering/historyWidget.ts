/* SoAI - Studio history rows, cards and list chrome [frontend/assets/ts/pages/studio/rendering/historyWidget.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { i18n } from '@core/i18n/index.ts';
import { renderLabelAttributes, type TrustedHtml } from '@core/security/public.ts';
import { EMPTY_UI_HTML, joinUiHtml, uiAttr, uiAttributes, uiHtml } from '@core/security/uiHtml.ts';
import { STUDIO_ACTIONS } from '@pages/studio/actions.ts';
import type { StudioCatalog } from '@pages/studio/contracts/catalogDomain.ts';
import type { StudioHistoryError, StudioHistoryFilters, StudioJob } from '@pages/studio/contracts/sessionDomain.ts';
import { HISTORY_FILTER_FIELDS, hasHistoryImage, HISTORY_STACK_LAYERS, historyFilterLabel, historyFilterOptions, historyImagesLabel, historyMeta, historyStackDepth, historyStackSize, historyThumbAspect, historyTime } from '@pages/studio/mappers/historyPresentationDomain.ts';
import { jobCount, jobOperation } from '@pages/studio/mappers/jobPresentationDomain.ts';
import { isTaskTerminal, presentJobStatus } from '@pages/studio/mappers/jobStatusDomain.ts';
import { renderJobRowDetails, renderJobRowTitle, statusFor } from '@pages/studio/rendering/jobListRowWidget.ts';
import { button, iconSlot, statusBadge } from '@pages/studio/rendering/studioMarkupDomain.ts';

interface StudioHistoryItemContext {
    readonly catalog: StudioCatalog | null;
    readonly nowMs: number;
}

const historyThumbIcon = (job: StudioJob) => {
    const operation = job.task?.imageUnavailable ? null : jobOperation(job);
    const failed = presentJobStatus(job).tone === 'error';
    return operation === 'image_upscale' ? 'fullscreen' : failed && !hasHistoryImage(job) ? 'warning' : 'file-image';
};

const historyThumbPlaceholder = (job: StudioJob) => {
    const { key } = presentJobStatus(job);
    return !isTaskTerminal(job.task) && (key === 'running' || key === 'starting' || key === 'queued') ? 'loading' : historyThumbIcon(job);
};

const historyThumbMarkup = (placeholder: ReturnType<typeof historyThumbPlaceholder>): TrustedHtml => uiHtml`<span class="ui-icon-slot studio-history-thumb-icon" data-thumb-placeholder="${placeholder}" aria-hidden="true">${placeholder === 'loading' ? uiHtml`<span class="loading-spinner"></span>` : iconSlot(placeholder, 18)}</span>`;

const renderHistoryThumb = (job: StudioJob): TrustedHtml => {
    const size = historyStackSize(job);
    const several = jobCount(job) > 1;
    const layers = several ? Array.from({ length: HISTORY_STACK_LAYERS }, (_layer, position) => uiHtml`<span class="studio-history-layer" data-stack-layer="${String(HISTORY_STACK_LAYERS - position)}"></span>`) : [];
    const count = several ? uiHtml`<span class="studio-history-stack-count" data-studio-ref="stack" role="img" aria-label="${uiAttr(historyImagesLabel(size))}">${iconSlot('copy', 12, 1.7)}<span data-studio-ref="stack-count">${i18n.formatNumber(size)}</span></span>` : EMPTY_UI_HTML;
    return uiHtml`<div class="studio-history-thumb" data-studio-ref="thumb" data-stack="${String(historyStackDepth(job))}" style="--studio-thumb-aspect: ${uiAttr(historyThumbAspect(job))}">${joinUiHtml(layers)}<div class="studio-history-front" data-studio-ref="thumb-front">${historyThumbMarkup(historyThumbPlaceholder(job))}</div>${count}</div>`;
};

const renderHistoryItem = (job: StudioJob, context: StudioHistoryItemContext): TrustedHtml => {
    const status = statusFor(job);
    const created = job.task?.createdAtMs ?? context.nowMs;
    return uiHtml`<div class="studio-history-item" role="listitem" data-history="${uiAttr(job.taskId ?? '')}" data-presence>
        ${renderHistoryThumb(job)}
        <div class="studio-history-item-body">
            ${renderJobRowTitle(job, true)}
            ${renderJobRowDetails(historyMeta(job, context.catalog), uiHtml`${iconSlot('clock', 12, 1.7)}<span data-studio-ref="history-time">${historyTime(created, context.nowMs)}</span>`)}
        </div>
        ${statusBadge(status.label, status.tone, status.done)}
        <div class="ui-collection-list__actions studio-history-actions" data-studio-ref="actions"></div>
    </div>`;
};

const renderHistoryGroup = (key: string, label: string): TrustedHtml => uiHtml`<div class="studio-history-date-section" role="group" data-group="${uiAttr(key)}"><div class="studio-history-group"><h3 class="studio-history-group-label" data-presence data-presence-visual-only>${label}</h3><span class="studio-history-group-count" data-studio-ref="history-group-count" data-presence data-presence-visual-only></span></div><div class="studio-history-group-items"></div></div>`;

const renderHistoryLoading = (): TrustedHtml => uiHtml`<div class="loading-container studio-history-loading" role="status" aria-live="polite" data-presence><span class="loading-spinner" aria-hidden="true"></span><span class="loading-text">${i18n.t('studio.history.loading')}</span></div>`;

const renderHistoryBack = (): TrustedHtml => uiHtml`<div class="studio-history-back">${button(i18n.t('common.previous'), { action: STUDIO_ACTIONS.historyMore, small: true })}</div>`;

const renderHistoryFooter = (type: 'error' | 'paging' | 'end', error: StudioHistoryError | null, summary: string): TrustedHtml => {
    if (type === 'error') return uiHtml`<div class="form-disclaimer form-disclaimer-error studio-history-error" data-presence-key="history-error" role="alert"><span>${error?.message ?? ''}</span>${error?.retryable === true ? button(i18n.t('common.retry'), { action: STUDIO_ACTIONS.historyMore, small: true, icon: 'refresh' }) : EMPTY_UI_HTML}</div>`;
    if (type === 'paging') return uiHtml`<div class="studio-history-pagination">${button(i18n.t('common.next'), { action: STUDIO_ACTIONS.historyMore, small: true })}</div>`;
    return summary === '' ? EMPTY_UI_HTML : uiHtml`<span class="studio-history-end">${summary}</span>`;
};

const historyEmptyText = (query: string, filtered: boolean): string => (query !== '' ? i18n.t('studio.history.noMatch', { query }) : filtered ? i18n.t('studio.history.noFilterMatch') : i18n.t('studio.history.empty'));

const renderHistoryFilters = (filters: StudioHistoryFilters): TrustedHtml => joinUiHtml(HISTORY_FILTER_FIELDS.map((field) => uiHtml`<span class="dropdown-select page-header-filter-select-shell"><select class="page-header-filter-select" data-history-filter="${field}" aria-label="${uiAttr(historyFilterLabel(field))}">${joinUiHtml(historyFilterOptions(field).map(([value, label]) => uiHtml`<option value="${uiAttr(value)}" ${uiAttributes({ selected: filters[field] === value })}>${label}</option>`))}</select></span>`));

const renderHistoryTools = (label: string): TrustedHtml => uiHtml`<button type="button" class="ui-icon-button ui-variant-neutral studio-history-layout-toggle" data-action="${STUDIO_ACTIONS.historyLayout}" ${renderLabelAttributes(label)}></button>`;

export { historyEmptyText, historyThumbIcon, historyThumbMarkup, historyThumbPlaceholder, renderHistoryFilters, renderHistoryBack, renderHistoryFooter, renderHistoryGroup, renderHistoryItem, renderHistoryLoading, renderHistoryTools };
