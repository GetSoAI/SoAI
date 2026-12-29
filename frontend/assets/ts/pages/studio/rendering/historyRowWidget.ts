/* SoAI - Incremental Studio history row presentation [frontend/assets/ts/pages/studio/rendering/historyRowWidget.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { replaceContentWithFade } from '@core/animations/contentReplacement.ts';
import type { StudioCatalog } from '@pages/studio/contracts/catalogDomain.ts';
import type { StudioHistoryLayout, StudioJob } from '@pages/studio/contracts/sessionDomain.ts';
import { i18n } from '@core/i18n/index.ts';
import { syncAttributeValue, syncStyleProperty, syncTextContent } from '@core/dom/patching.ts';
import { setSegmentedBadge } from '@core/ui/controls/segmentedcontrol/view.ts';
import { setTooltipText } from '@core/ui/tooltips/tooltipAttributes.ts';
import { optionalStudioChild, studioRef } from '@pages/studio/dom.ts';
import { historyImagesLabel, historyMeta, historyStackDepth, historyStackSize, historyThumbAspect, historyTime } from '@pages/studio/mappers/historyPresentationDomain.ts';
import { patchJobRowDetails } from '@pages/studio/rendering/jobListRowWidget.ts';
import type { StudioAccess } from '@core/studio/access.ts';
import { syncHistoryActions } from '@pages/studio/rendering/historyActionsWidget.ts';
import { historyThumbMarkup, historyThumbPlaceholder, renderHistoryBack } from '@pages/studio/rendering/historyWidget.ts';

import { requireSingleRootElement } from '@core/dom/parseSingleRootElement.ts';

const COUNT_LIMIT = 999;

const patchHistoryThumbnail = (row: HTMLElement, nextPlaceholder: ReturnType<typeof historyThumbPlaceholder>): void => {
    const placeholder = optionalStudioChild(row, '[data-thumb-placeholder]', HTMLElement);
    if (placeholder === null) return;
    replaceContentWithFade(
        placeholder,
        nextPlaceholder,
        () => {
            const replacement = requireSingleRootElement({ documentRef: row.ownerDocument, html: historyThumbMarkup(nextPlaceholder) });
            placeholder.dataset['thumbPlaceholder'] = nextPlaceholder;
            placeholder.replaceChildren(...replacement.childNodes);
        },
        placeholder.dataset['thumbPlaceholder'] ?? null
    );
};

const syncHistoryStack = (row: HTMLElement, job: StudioJob): void => {
    const thumb = studioRef(row, 'thumb');
    const stack = studioRef(row, 'stack');
    const count = studioRef(row, 'stack-count');
    const size = historyStackSize(job);
    if (thumb !== null) {
        syncAttributeValue(thumb, 'data-stack', String(historyStackDepth(job)));
        syncStyleProperty(thumb, '--studio-thumb-aspect', historyThumbAspect(job));
    }
    if (stack === null || count === null || size < 2) return;
    syncAttributeValue(stack, 'aria-label', historyImagesLabel(size));
    syncTextContent(count, i18n.formatNumber(size));
};

const patchHistoryRow = (row: HTMLElement, job: StudioJob, catalog: StudioCatalog | null, layout: StudioHistoryLayout, access: StudioAccess): void => {
    patchHistoryThumbnail(row, studioRef(row, 'thumb')?.hasAttribute('data-thumbnail-error') === true ? 'warning' : historyThumbPlaceholder(job));
    syncHistoryStack(row, job);
    patchJobRowDetails(row, job, historyMeta(job, catalog));
    const time = studioRef(row, 'history-time');
    if (time !== null && job.task !== null) {
        const date = historyTime(job.task.createdAtMs, Date.now());
        if (time.textContent !== date) time.textContent = date;
    }
    syncHistoryActions(row, job, layout, access);
};

const syncHistoryBack = (list: HTMLElement, needed: boolean): void => {
    const current = optionalStudioChild(list, ':scope > .studio-history-back', HTMLElement);
    if (needed && current === null) list.prepend(requireSingleRootElement({ documentRef: list.ownerDocument, html: renderHistoryBack() }));
    if (!needed) current?.remove();
};

const syncHistoryCount = (badge: HTMLElement, total: number | null, animate: boolean): void => {
    if (total === null || total === 0) {
        setSegmentedBadge(badge, null, animate);
        return;
    }
    const text = total > COUNT_LIMIT ? `${i18n.formatNumber(COUNT_LIMIT)}+` : i18n.formatNumber(total);
    const label = total > COUNT_LIMIT ? i18n.t('studio.history.countOver', { count: i18n.formatNumber(COUNT_LIMIT) }) : i18n.plural('studio.history.count', total, { count: i18n.formatNumber(total) });
    syncAttributeValue(badge, 'aria-label', label);
    setTooltipText(badge, label);
    setSegmentedBadge(badge, text, animate);
};

export { patchHistoryThumbnail, patchHistoryRow, syncHistoryBack, syncHistoryCount };
