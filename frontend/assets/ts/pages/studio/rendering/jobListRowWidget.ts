/* SoAI - Studio task and history row presentation [frontend/assets/ts/pages/studio/rendering/jobListRowWidget.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { syncAttributeValue, syncTextContent } from '@core/dom/patching.ts';
import { syncStudioHint, updateStudioDisclosureText } from '@pages/studio/rendering/composerElementsWidget.ts';
import { i18n } from '@core/i18n/index.ts';
import { renderLabelAttributes, type TrustedHtml } from '@core/security/public.ts';
import { uiAttr, uiAttributes, uiHtml } from '@core/security/uiHtml.ts';
import { STUDIO_ACTIONS } from '@pages/studio/actions.ts';
import type { StudioJob } from '@pages/studio/contracts/sessionDomain.ts';
import { studioRef } from '@pages/studio/dom.ts';
import { jobTitle, operationTitle } from '@pages/studio/mappers/jobPresentationDomain.ts';
import { presentJobStatus, TONE_CLASS } from '@pages/studio/mappers/jobStatusDomain.ts';

const titleLabel = (job: StudioJob): string | null => {
    const title = jobTitle(job);
    return title === '' ? null : title;
};

const titleMarkup = (title: string | null): TrustedHtml => (title === null ? uiHtml`<span class="studio-skeleton-line" aria-hidden="true"></span>` : uiHtml`${title}`);

const statusFor = (job: StudioJob): { label: string; tone: string; done: boolean } => {
    const status = presentJobStatus(job);
    return { label: status.label, tone: TONE_CLASS[status.tone], done: status.key === 'completed' };
};

const openLabel = (job: StudioJob, title: string | null): string => i18n.t('studio.history.openLabel', { title: title ?? operationTitle(job.task !== null && !job.task.imageUnavailable ? job.task.operation : 'image_generation') });

const renderJobRowTitle = (job: StudioJob, suspendPresence: boolean): TrustedHtml => {
    const title = titleLabel(job);
    return uiHtml`<span class="studio-title-slot"><button type="button" class="studio-history-open" data-tooltip-side="below" ${uiAttributes({ 'data-presence-suspended': suspendPresence })} data-action="${STUDIO_ACTIONS.openHistory}" ${renderLabelAttributes(openLabel(job, title))}><span class="${uiAttr(`studio-job-row-title${title === null ? ' is-placeholder' : ''}`)}" dir="auto" data-studio-ref="title">${titleMarkup(title)}</span></button></span>`;
};

const renderJobRowDetails = (meta: string, date: TrustedHtml): TrustedHtml => uiHtml`<div class="studio-history-details"><span data-tooltip-overflow="text" class="studio-job-row-meta" data-studio-ref="meta">${meta}</span><span class="studio-history-date"><span class="studio-history-date-separator" aria-hidden="true"> · </span>${date}</span></div>`;

const patchJobRowDetails = (row: HTMLElement, job: StudioJob, meta: string): void => {
    const { label, tone, done } = statusFor(job);
    const pill = studioRef(row, 'pill');
    if (pill !== null) {
        const className = `ui-status-badge ${tone}`;
        if (pill.className !== className) pill.className = className;
        syncStudioHint(pill, done ? '' : label);
    }
    const title = studioRef(row, 'title');
    const text = titleLabel(job);
    if (title !== null && text !== null && (title.classList.contains('is-placeholder') || title.textContent !== text)) {
        title.classList.remove('is-placeholder');
        syncTextContent(title, text);
        const button = title.closest('button');
        if (button !== null) syncAttributeValue(button, 'aria-label', openLabel(job, text));
    }
    updateStudioDisclosureText(studioRef(row, 'meta'), meta);
};

export { patchJobRowDetails, renderJobRowDetails, renderJobRowTitle, statusFor };
