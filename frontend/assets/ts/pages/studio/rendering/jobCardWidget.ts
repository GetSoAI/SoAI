/* SoAI - Studio job card and output tile markup [frontend/assets/ts/pages/studio/rendering/jobCardWidget.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { studioMediaErrorMessage } from '@pages/studio/services/outputMediaManager.ts';
import { glideReorderTarget } from '@core/animations/reorderMotion.ts';
import { i18n } from '@core/i18n/index.ts';
import { syncTextContent } from '@core/dom/patching.ts';
import { renderLabelAttributes, type TrustedHtml } from '@core/security/public.ts';
import { EMPTY_UI_HTML, joinUiHtml, uiAttr, uiAttributes, uiHtml } from '@core/security/uiHtml.ts';
import { renderPageNavigationButtons } from '@core/ui/controls/pageNavigation.ts';
import { getIconSync } from '@core/ui/icons/iconservice/public.ts';
import { renderShimmerText, setShimmerText } from '@core/ui/media/shimmerText.ts';
import { STUDIO_BATCH_LIMIT } from '@core/api/contracts/studioDeletionContracts.ts';
import type { StudioAccess } from '@core/studio/access.ts';
import { STUDIO_ACTIONS } from '@pages/studio/actions.ts';
import type { StudioJob, StudioSessionState } from '@pages/studio/contracts/sessionDomain.ts';
import type { StudioDeletionFailure, StudioFollowUp } from '@core/api/contracts/studioContracts.ts';
import { isJsonObject } from '@core/types/jsonValues.ts';
import { formatDimensions, type StudioDimensions } from '@pages/studio/mappers/geometryDomain.ts';
import { optionalStudioChild, requireStudioChild } from '@pages/studio/dom.ts';
import { morphStudioElements } from '@pages/studio/rendering/composerElementsWidget.ts';
import { batchCompact, batchMeta, batchOutputsHidden, batchRunActive, batchSlots, batchTitle, isGroupedResult, isRejectedSubmission, isResultGroupSuppressed, type StudioBatchSlot } from '@pages/studio/mappers/batchDomain.ts';
import { isCancellable, isDeletionActive, isRemovableTile, isRenamable, isStudioOutputAvailableForHandoff, jobCount, jobModelLabel, jobOperation, jobPrompt, jobTitle, operationTitle, outputSize, tileState, type StudioTileState } from '@pages/studio/mappers/jobPresentationDomain.ts';
import { definitiveSubmissionFailure, errorCopy, presentBatchStatus, presentJobStatus, retryableOutputCount, submissionFailure, type StudioStatus } from '@pages/studio/mappers/jobStatusDomain.ts';
import { button, cancellationControlState, iconSlot, loadingRow, overlayChip, roundButton } from '@pages/studio/rendering/studioMarkupDomain.ts';

const LABEL_LENGTH = 120;
const BREATHING_GRID = uiHtml`<span class="studio-breathing-grid" dir="ltr" aria-hidden="true"><span class="studio-breathing-grid-wave"></span></span>`;
const TILE_ASPECT_PROPERTY = '--studio-tile-aspect';
const STATUS_LED_CLASS: Readonly<Record<StudioStatus['key'], string>> = {
    unreadable: 'status-led-red',
    submitting: 'status-led-pending',
    checking: 'status-led-pending',
    rejected: 'status-led-red',
    unknown: 'status-led-red',
    cancelling: 'status-led-orange',
    uncertain: 'status-led-orange',
    unavailable: 'status-led-orange',
    completed: 'status-led-green',
    interrupted: 'status-led-red',
    partial: 'status-led-orange',
    blocked: 'status-led-red',
    failed: 'status-led-red',
    cancelled: 'status-led-green',
    starting: 'status-led-pending',
    running: 'status-led-orange',
    queued: 'status-led-pending'
};

interface StudioTileContext {
    readonly state: StudioSessionState;
    readonly deferred: boolean;
    readonly readFiles: boolean;
    readonly grouped: boolean;
    readonly canCancel: boolean;
}

const renderStatus = (status: StudioStatus): TrustedHtml => uiHtml`<span class="${uiAttr(`status-led status-led-sm ${STATUS_LED_CLASS[status.key]}`)}" aria-hidden="true"></span><span>${status.label}</span><span aria-hidden="true"> · </span>`;

const renderRenameButtons = (jobs: readonly StudioJob[], access: StudioAccess): readonly TrustedHtml[] => {
    if (!access.rename || jobs.length > STUDIO_BATCH_LIMIT || !jobs.every(isRenamable)) return [];
    return [roundButton('modal-close', 'close', i18n.t('common.cancel'), STUDIO_ACTIONS.cancelRename, { className: 'u-hidden' }), roundButton('success', 'check', i18n.t('common.save'), STUDIO_ACTIONS.saveTitle, { className: 'u-hidden' })];
};

const recoveryFor = (job: StudioJob, status: StudioStatus): { placement: 'error' | 'separate'; content: TrustedHtml } | null => {
    const task = job.task;
    if (task === null || task.imageUnavailable) return null;
    if (status.key === 'uncertain' || status.key === 'unavailable') return { placement: 'separate', content: button(i18n.t('studio.job.verify'), { action: STUDIO_ACTIONS.verifyJob, small: true }) };
    if (task.publicError?.code === 'image_memory_exhausted') return { placement: 'separate', content: button(i18n.t('studio.job.adjust'), { action: STUDIO_ACTIONS.useHistorySettings, small: true }) };
    if (status.key === 'partial' && retryableOutputCount(task) > 0) return { placement: 'separate', content: button(i18n.t('studio.job.retryMissing'), { action: STUDIO_ACTIONS.retryJob, small: true, variant: 'neutral' }) };
    const blocked = task.outputProgress !== null ? task.outputProgress.blocked > 0 : task.outputs.some((output) => output.type === 'blocked');
    if (blocked) return { placement: 'separate', content: button(i18n.t('studio.job.revise'), { action: STUDIO_ACTIONS.useHistorySettings, small: true }) };
    if (status.key === 'failed' || status.key === 'interrupted') return { placement: 'error', content: button(i18n.t('studio.job.runAgain'), { action: STUDIO_ACTIONS.retryJob, small: true, variant: 'neutral' }) };
    return null;
};

const notice = (key: string, tone: '' | 'warning' | 'error', content: TrustedHtml, alert = false, action: TrustedHtml = EMPTY_UI_HTML) => ({ key, tone, content, alert, action });
type StudioNotice = ReturnType<typeof notice>;

const disclaimer = ({ key, tone, content, alert, action }: StudioNotice): TrustedHtml => uiHtml`<div class="${uiAttr(`form-disclaimer${tone ? ` form-disclaimer-${tone}` : ''} studio-job-notice`)}" ${uiAttributes({ 'data-presence': true, 'data-presence-atomic': true, 'data-presence-key': `notice:${key}`, 'data-has-action': action.html !== '' ? 'true' : null, role: alert ? 'alert' : null })}><span dir="auto">${content}</span>${action}</div>`;

const RETAINED_PATH_LIMIT = 3;

const retainedPaths = (error: StudioDeletionFailure): string[] => {
    const retained = error.details?.['retained'];
    if (!Array.isArray(retained)) return [];
    return retained.flatMap((item) => (isJsonObject(item) && typeof item['path'] === 'string' ? [item['path']] : [])).slice(0, RETAINED_PATH_LIMIT);
};

const deletionNotice = (job: StudioJob): StudioNotice | null => {
    const deletion = job.task?.deletion ?? null;
    if (deletion === null) return null;
    if (isDeletionActive(job)) return notice('deleting', '', uiHtml`${i18n.t('studio.delete.deleting')}`);
    if (deletion.error === null) return null;
    const copy = errorCopy(deletion.error);
    const paths = retainedPaths(deletion.error);
    const kept = paths.length === 0 ? EMPTY_UI_HTML : uiHtml` <span dir="ltr">${paths.join(', ')}</span>`;
    const reference = deletion.error.traceId === null ? EMPTY_UI_HTML : uiHtml` ${i18n.t('studio.delete.reference', { reference: deletion.error.traceId })}`;
    return notice('deletion-failed', 'error', uiHtml`<strong>${copy.title}.</strong> ${copy.action}${kept}${reference}`);
};

const renderNotices = (job: StudioJob, showRejection = true, present = disclaimer): TrustedHtml => {
    const status = presentJobStatus(job);
    const notices: TrustedHtml[] = [];
    const localError = showRejection ? submissionFailure(job) : null;
    const taskError = job.task?.publicError ?? null;
    const recovery = recoveryFor(job, status);
    if (localError !== null) {
        const copy = errorCopy(localError);
        if (localError.code === 'unknown') notices.push(present(notice('local-error', 'warning', uiHtml`${localError.message}`, true, button(i18n.t('common.retry'), { action: STUDIO_ACTIONS.refreshJob, small: true, icon: 'refresh' }))));
        else notices.push(present(notice('local-error', 'error', uiHtml`<strong>${copy.title}.</strong> ${copy.action}`, true)));
    } else if (recovery?.placement === 'error' || (taskError !== null && (status.key === 'failed' || status.key === 'partial' || status.key === 'interrupted' || status.key === 'blocked'))) {
        const copy = errorCopy(taskError);
        notices.push(present(notice('task-error', status.key === 'partial' ? 'warning' : 'error', uiHtml`<strong>${copy.title}.</strong> ${copy.action}`, false, recovery?.placement === 'error' ? recovery.content : EMPTY_UI_HTML)));
    }
    if (status.key === 'unreadable') notices.push(present(notice('unreadable', 'warning', uiHtml`${job.task?.publicErrorMessage ?? ''} ${errorCopy({ code: 'invalid_record', message: '' }).action}`)));
    if (status.key === 'uncertain') notices.push(present(notice('uncertain', 'warning', uiHtml`${i18n.t('studio.job.uncertainNotice')}`)));
    if (status.key === 'unavailable') notices.push(present(notice('unavailable', 'warning', uiHtml`${i18n.t('studio.job.missingNotice')}`)));
    if (job.recoveryFailed) notices.push(present(notice('recovery-failed', 'warning', uiHtml`${i18n.t('studio.job.recoveryFailed')}`, false, button(i18n.t('common.retry'), { action: STUDIO_ACTIONS.refreshJob, small: true, icon: 'refresh' }))));
    const deletion = deletionNotice(job);
    if (deletion !== null) notices.push(present(deletion));
    if (job.task?.cleanupPending) notices.push(present(notice('cleanup', '', uiHtml`${i18n.t('studio.job.cleanupNotice')}`)));
    if (job.local?.usedPrompt) notices.push(uiHtml`<details class="studio-job-disclosure" data-presence-key="translated-prompt"><summary>${iconSlot('translate', 14)}<span>${i18n.t('studio.job.translatedWith', { model: job.local.translatedWith ?? '' })}</span></summary><p dir="ltr">${job.local.usedPrompt}</p></details>`);
    const paged = job.task !== null && !job.task.imageUnavailable && job.task.outputProgress !== null;
    const previous = paged && job.outputAfter >= 0;
    const next = paged && job.nextOutput !== null;
    const navigation = previous || next ? renderPageNavigationButtons({ action: STUDIO_ACTIONS.outputsPrevious, label: i18n.t('studio.job.previousImages'), disabled: !previous }, { action: STUDIO_ACTIONS.outputsNext, label: i18n.t('studio.job.nextImages'), disabled: !next }, getIconSync) : EMPTY_UI_HTML;
    const action = recovery?.placement === 'separate' ? recovery.content : EMPTY_UI_HTML;
    if (action.html || navigation.html) notices.push(uiHtml`<div class="ui-action-row studio-job-recovery" data-presence-key="recovery-action">${action}${navigation.html ? uiHtml`<div class="ui-action-row ui-action-row--nowrap studio-job-output-navigation">${navigation}</div>` : EMPTY_UI_HTML}</div>`);
    return joinUiHtml(notices);
};

const relationFor = (job: StudioJob): TrustedHtml => {
    const operation = jobOperation(job);
    if (operation === 'image_generation') return EMPTY_UI_HTML;
    const source = job.local?.source ?? null;
    const target = outputSize(job, 0);
    const masked = job.local?.masked === true;
    const sourceLabel = source?.label ?? i18n.t('studio.job.earlierImage');
    const label = operation === 'image_upscale' ? (source === null ? i18n.t('studio.job.upscaledTo', { size: formatDimensions(target.width, target.height) }) : `${formatDimensions(source.width, source.height)} → ${formatDimensions(target.width, target.height)}`) : masked ? i18n.t('studio.job.editedMasked') : i18n.t('studio.job.edited');
    const tooltip = operation === 'image_upscale' ? i18n.t('studio.job.upscaledFrom', { source: sourceLabel }) : masked ? i18n.t('studio.job.editedFromMasked', { source: sourceLabel }) : i18n.t('studio.job.editedFrom', { source: sourceLabel });
    const thumb = source === null ? uiHtml`<span class="studio-output-relation-thumb studio-output-relation-thumb--icon">${iconSlot(operation === 'image_upscale' ? 'fullscreen' : 'edit', 14)}</span>` : uiHtml`<img class="studio-output-relation-thumb" src="${uiAttr(source.src)}" alt="" draggable="false">`;
    return overlayChip(uiHtml`${thumb}<span class="studio-output-relation-label u-truncate" dir="ltr">${label}</span><span class="visually-hidden">. ${tooltip}</span>`, operation === 'image_upscale' ? 'orange' : '', tooltip);
};

const tileLabel = (job: StudioJob, index: number): string => i18n.t('studio.tile.label', { title: (jobPrompt(job) ?? jobTitle(job)).slice(0, LABEL_LENGTH), index: i18n.formatNumber(index + 1), count: i18n.formatNumber(jobCount(job)) });

const renderFrameContent = (job: StudioJob, index: number, tile: StudioTileState, context: StudioTileContext): TrustedHtml => {
    const size = outputSize(job, index, tile.kind === 'pending');
    if (tile.kind === 'pending') return uiHtml`<div class="studio-output-pending" data-studio-ref="pending" data-presence-visual-only ${uiAttributes({ 'data-studio-pending-delayed': tile.key === 'pending:loading' })}>${BREATHING_GRID}<span class="studio-output-pending-label inline-loading-status"><span class="inline-loading-status-spinner loading-spinner" aria-hidden="true"></span>${renderShimmerText(tile.text, 'inline-loading-status-text')}</span><span class="studio-output-pending-size" dir="ltr">${formatDimensions(size.width, size.height)}</span></div>`;
    if (tile.kind === 'notice') return uiHtml`<div class="studio-output-pending studio-output-pending--notice"><div><span class="studio-output-notice studio-output-notice-title">${iconSlot(tile.icon, 14)}<span>${tile.text}</span></span>${tile.detail ? uiHtml`<span class="studio-output-notice-detail">${tile.detail}</span>` : EMPTY_UI_HTML}</div></div>`;
    if (tile.kind === 'rejected') return uiHtml`<div class="studio-output-pending studio-output-pending--notice studio-output-pending--rejected" role="alert"><strong>${tile.title}</strong><span dir="auto">${tile.action}</span></div>`;
    if (context.deferred) return uiHtml`<div class="studio-output-pending studio-output-pending--notice">${iconSlot('file-image', 20)}<span class="studio-output-notice" dir="ltr">${formatDimensions(tile.output.width, tile.output.height)}</span>${button(i18n.t('studio.tile.openImage'), { action: STUDIO_ACTIONS.openOutput, small: true, attributes: uiHtml`data-load-only="true"` })}</div>`;
    const label = tileLabel(job, index);
    return uiHtml`<button type="button" class="studio-output-open" data-action="${STUDIO_ACTIONS.openOutput}" draggable="true" ${renderLabelAttributes(i18n.t('studio.tile.open', { label }))}><img class="studio-output-image ui-media-reveal" alt="${uiAttr(label)}" draggable="false" data-media-load-state="loading"></button><div class="studio-output-media-loading">${loadingRow(i18n.t('common.loading'), 'studio-loading studio-loading-chip')}</div>`;
};

const renderUnavailableMedia = (missing = false, error: Error | null = null): TrustedHtml => uiHtml`<div class="studio-output-pending studio-output-pending--notice" data-studio-ref="media-unavailable">${iconSlot('warning', 20)}<span class="studio-output-notice" role="status">${missing ? i18n.t('studio.tile.missing') : studioMediaErrorMessage(error)}</span>${button(i18n.t('common.retry'), { action: STUDIO_ACTIONS.openOutput, small: true, variant: 'neutral', attributes: uiHtml`data-load-only="true"` })}</div>`;

const frameClass = (tile: StudioTileState, context: StudioTileContext): string => `studio-output-frame${tile.kind === 'pending' ? ' is-pending' : ''}${tile.kind === 'ready' && !context.deferred ? ' is-media-loading' : ''}`;

const followUpChip = (followUp: StudioFollowUp | null): TrustedHtml => {
    if (followUp === null) return EMPTY_UI_HTML;
    const failed = followUp.state === 'failed';
    const label = failed ? i18n.t('studio.followUp.failed') : followUp.state === 'cancelled' ? i18n.t('studio.followUp.cancelled') : i18n.t('studio.output.original');
    const tooltip = failed ? (followUp.error?.message ?? null) : followUp.state === 'pending' ? i18n.t('studio.followUp.pendingTooltip') : followUp.state === 'admitted' ? i18n.t('studio.followUp.originalTooltip') : null;
    return overlayChip(uiHtml`${iconSlot(failed ? 'warning' : 'file-image', 14)}<span class="studio-output-relation-label u-truncate">${label}</span>${tooltip === null ? EMPTY_UI_HTML : uiHtml`<span class="visually-hidden">. ${tooltip}</span>`}`, failed ? 'error' : '', tooltip);
};

const renderTileBadges = (job: StudioJob, index: number, state: StudioSessionState): TrustedHtml => {
    const tile = tileState(job, index, state);
    if (tile.kind !== 'ready') return EMPTY_UI_HTML;
    const chip = index === 0 ? relationFor(job) : EMPTY_UI_HTML;
    const followUp = followUpChip(tile.output.followUp);
    return uiHtml`${chip}${followUp}`;
};

const renderTileOverlays = (job: StudioJob, index: number, context: StudioTileContext): TrustedHtml => {
    const tile = tileState(job, index, context.state);
    if (context.grouped) {
        if (tile.kind === 'rejected') return uiHtml`<div class="studio-output-actions">${roundButton('modal-close', 'close', i18n.t('studio.job.dismiss'), STUDIO_ACTIONS.deleteRejectedJob)}</div>`;
        if (tile.kind === 'pending' && (tile.knownPending || job.task === null)) {
            return uiHtml`<div class="studio-output-actions">${roundButton('delete', 'close', jobCount(job) > 1 ? i18n.t('studio.job.cancelRemaining') : i18n.t('studio.job.cancel'), STUDIO_ACTIONS.cancelOutputTask, { attributes: uiAttributes(cancellationControlState(context.canCancel, isCancellable(job))) })}</div>`;
        }
        if (!isRemovableTile(job, tile)) return EMPTY_UI_HTML;
        const remove = roundButton('modal-close', 'close', i18n.t('studio.tile.removeFromGroup'), STUDIO_ACTIONS.removeOutput);
        const more = tile.kind === 'ready' && context.readFiles && !isDeletionActive(job) ? roundButton('settings', 'ellipsis', i18n.t('studio.job.more'), STUDIO_ACTIONS.outputMenu, { className: 'studio-output-more', attributes: uiHtml`aria-haspopup="true" aria-expanded="false"` }) : EMPTY_UI_HTML;
        return uiHtml`<div class="studio-output-actions">${remove}<div class="page-actions">${more}</div></div>`;
    }
    if (tile.kind !== 'ready' || context.deferred || !context.readFiles || !isStudioOutputAvailableForHandoff(job, index)) return EMPTY_UI_HTML;
    return roundButton('success', 'download', i18n.t('studio.tile.download'), STUDIO_ACTIONS.downloadOutput, { className: 'studio-output-download' });
};

const tileAspect = (size: StudioDimensions): string => `${String(size.width)} / ${String(size.height)}`;

const syncPendingTile = (slot: HTMLElement, frame: HTMLElement, job: StudioJob, index: number, tile: Extract<StudioTileState, { kind: 'pending' }>): void => {
    if (slot.dataset['tile'] !== tile.key) {
        slot.dataset['tile'] = tile.key;
        const status = optionalStudioChild(frame, '.studio-output-pending-label', HTMLElement);
        if (status !== null) {
            setShimmerText(requireStudioChild(status, '.ui-shimmer-text', HTMLElement), tile.text, (update) => {
                const { offsetLeft, offsetTop } = status;
                update();
                glideReorderTarget(status, { x: 0, y: 0 }, { x: offsetLeft - status.offsetLeft, y: offsetTop - status.offsetTop });
            });
        }
    }
    const size = outputSize(job, index, true);
    const aspect = tileAspect(size);
    if (frame.style.getPropertyValue(TILE_ASPECT_PROPERTY) === aspect) return;
    morphStudioElements([[frame, () => frame.style.setProperty(TILE_ASPECT_PROPERTY, aspect)]]);
    const dimensions = optionalStudioChild(frame, '.studio-output-pending-size', HTMLElement);
    if (dimensions !== null) syncTextContent(dimensions, formatDimensions(size.width, size.height));
};

const renderTile = (job: StudioJob, index: number, context: StudioTileContext): TrustedHtml => {
    const tile = tileState(job, index, context.state);
    const aspect = tileAspect(outputSize(job, index, tile.kind === 'pending'));
    return uiHtml`<div class="studio-output" data-job="${uiAttr(job.key)}" data-output="${String(index)}" data-tile="${uiAttr(tile.key)}" data-grouped="${String(context.grouped)}"><div class="${uiAttr(frameClass(tile, context))}" data-presence-morph="manual" style="${uiAttr(`${TILE_ASPECT_PROPERTY}:${aspect}`)}">${renderFrameContent(job, index, tile, context)}<div class="studio-output-overlays" data-studio-ref="overlays">${renderTileOverlays(job, index, context)}</div></div></div>`;
};

const renderBatchButtons = (jobs: readonly StudioJob[], access: StudioAccess, standalone = false): readonly TrustedHtml[] => {
    const items = [roundButton('modal-close', 'close', jobs.every(isRejectedSubmission) ? i18n.t('studio.job.dismiss') : i18n.t('studio.job.hide'), STUDIO_ACTIONS.closeJob, { className: 'studio-job-close' })];
    if (jobs.some((job) => job.task !== null)) items.push(uiHtml`<div class="page-actions studio-job-menu-wrap" data-action="${STUDIO_ACTIONS.jobMenu}">${roundButton('settings', 'ellipsis', i18n.t('studio.job.more'), STUDIO_ACTIONS.jobMenu, { className: 'studio-job-more', attributes: uiHtml`aria-haspopup="true" aria-expanded="false"` })}</div>`);
    if (!standalone) items.push(...renderRenameButtons(jobs, access));
    return items;
};

const renderBatchNotices = (jobs: readonly StudioJob[], grouped: boolean, catalog: StudioSessionState['catalog']): TrustedHtml => {
    const problems: { job: StudioJob; entry: StudioNotice }[] = [];
    const other = joinUiHtml(
        jobs.map(
            (job) =>
                uiHtml`<div class="studio-job-notices" data-job="${uiAttr(job.key)}" data-presence-key="${uiAttr(`job:${job.key}`)}">${renderNotices(job, !grouped || definitiveSubmissionFailure(job) === null, (entry) => {
                    if (entry.tone === '') return disclaimer(entry);
                    problems.push({ job, entry });
                    return EMPTY_UI_HTML;
                })}</div>`
        )
    );
    const first = problems[0];
    if (first === undefined) return other;
    if (problems.length === 1) return uiHtml`<div class="studio-job-notices" data-presence-key="batch-message" data-job="${uiAttr(first.job.key)}">${disclaimer({ ...first.entry, key: 'batch-problems' })}</div>${other}`;

    const messages = new Map<string, { content: TrustedHtml; actions: TrustedHtml[] }>();
    for (const { job, entry } of problems) {
        const message = messages.get(entry.content.html) ?? { content: entry.content, actions: [] };
        messages.set(entry.content.html, message);
        if (entry.action.html === '') continue;
        const label = [jobTitle(job) || operationTitle(jobOperation(job)), jobModelLabel(job, catalog)].filter(Boolean).join(' · ');
        message.actions.push(uiHtml`<li class="studio-job-issue-action" data-job="${uiAttr(job.key)}"><span dir="auto">${label}</span>${entry.action}</li>`);
    }
    const tone = problems.some(({ entry }) => entry.tone === 'error') ? 'error' : 'warning';
    const sharedMessage = messages.size === 1;
    const details = joinUiHtml(Array.from(messages.values(), ({ content, actions }) => uiHtml`${sharedMessage ? EMPTY_UI_HTML : uiHtml`<div dir="auto">${content}</div>`}${actions.length > 0 ? uiHtml`<ul class="studio-job-issue-actions">${joinUiHtml(actions)}</ul>` : EMPTY_UI_HTML}`));
    if (details.html === '') return uiHtml`<div class="studio-job-notices" data-presence-key="batch-message">${disclaimer({ ...first.entry, key: 'batch-problems', tone })}</div>${other}`;
    return uiHtml`<div class="studio-job-notices" data-presence-key="batch-disclosure"><details class="${uiAttr(`form-disclaimer form-disclaimer-${tone} studio-job-notice studio-job-disclosure studio-job-issues`)}" data-presence-key="notice:batch-problems" data-presence data-presence-atomic><summary>${iconSlot('chevron-down', 14)}<span dir="auto">${sharedMessage ? first.entry.content : i18n.t('studio.jobMenu.details')}</span></summary>${details}</details></div>${other}`;
};

const renderTitleText = (title: string): TrustedHtml => (title === '' ? uiHtml`<span class="studio-skeleton-line" aria-hidden="true"></span><span class="visually-hidden">${i18n.t('common.loading')}</span>` : uiHtml`${title}`);

const presentBatch = (state: StudioSessionState, jobs: readonly StudioJob[], index?: number) => {
    const grouped = index === undefined && isGroupedResult(state, jobs);
    const slots = index === undefined ? batchSlots(state, jobs, grouped) : jobs.map((job) => ({ job, index }));
    return {
        grouped,
        suppressed: index === undefined && isResultGroupSuppressed(state, jobs),
        jobs: jobs.length,
        active: batchRunActive(jobs),
        status: presentBatchStatus(jobs),
        slots,
        title: batchTitle(jobs),
        meta: batchMeta(jobs, state.catalog, index === undefined),
        buttons: renderBatchButtons(jobs, state.access, index !== undefined),
        notices: index === undefined ? renderBatchNotices(jobs, grouped, state.catalog) : EMPTY_UI_HTML,
        compact: index === undefined && batchCompact(jobs),
        hidden: index === undefined && slots.length === 0 && batchOutputsHidden(state, jobs)
    };
};

type StudioBatchPresentation = ReturnType<typeof presentBatch>;

const renderBatchRow = (key: string, presentation: StudioBatchPresentation, time: string, tiles: (slot: StudioBatchSlot) => TrustedHtml): TrustedHtml => {
    const { jobs, active, status, slots, title, meta, buttons, notices, compact, hidden, suppressed } = presentation;
    const count = Math.max(1, slots.length);
    const titleId = `${key}-title`;
    return uiHtml`<article class="studio-job-row" data-batch="${uiAttr(key)}" data-jobs="${String(jobs)}" data-status="${status.key}" ${uiAttributes({ 'data-run-active': active ? 'true' : null, hidden: suppressed })} aria-labelledby="${uiAttr(titleId)}" data-presence data-presence-atomic>
        <div class="studio-job-row-header">
            <div class="studio-job-row-main">
                <div class="studio-title-slot"><div data-tooltip-overflow="text" class="studio-job-row-title${title === '' ? ' is-placeholder' : ''}" id="${uiAttr(titleId)}" dir="auto" data-studio-ref="title">${renderTitleText(title)}</div></div>
                <div class="studio-job-row-meta u-truncate"><span class="studio-job-status" data-studio-ref="status" data-presence ${uiAttributes({ hidden: status.key === 'completed' })}>${status.key === 'completed' ? EMPTY_UI_HTML : renderStatus(status)}</span><span data-studio-ref="meta">${meta}</span><span aria-hidden="true"> · </span><span data-studio-ref="time">${time}</span></div>
            </div>
            <div class="ui-collection-list__actions studio-job-row-buttons" data-studio-ref="buttons">${joinUiHtml(buttons)}</div>
        </div>
        <div class="studio-job-row-notices" data-studio-ref="notices">${notices}</div>
        <div class="studio-outputs" data-studio-ref="outputs" data-count="${String(count)}" data-compact="${String(compact)}" ${uiAttributes({ hidden })}>${joinUiHtml(slots.map(tiles))}</div>
    </article>`;
};

export { presentBatch, renderBatchButtons, renderBatchRow, renderNotices, renderStatus, renderTile, renderTileBadges, renderTileOverlays, renderTitleText, renderUnavailableMedia, syncPendingTile, TILE_ASPECT_PROPERTY };
export type { StudioBatchPresentation, StudioTileContext };
