/* SoAI - Studio history card and list actions [frontend/assets/ts/pages/studio/rendering/historyActionsWidget.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { isAvailableFocusTarget } from '@core/dom/focusTarget.ts';
import { renderRoundActions } from '@core/roundActionMenu.ts';
import { i18n } from '@core/i18n/index.ts';
import { toTrustedUiHtml, type TrustedHtml } from '@core/security/public.ts';
import { EMPTY_UI_HTML, joinUiHtml, uiAttributes, uiHtml } from '@core/security/uiHtml.ts';
import type { IconName } from '@core/ui/icons/iconRegistry.generated.ts';
import type { StudioAccess } from '@core/studio/access.ts';
import { STUDIO_ACTIONS } from '@pages/studio/actions.ts';
import type { StudioHistoryLayout, StudioJob } from '@pages/studio/contracts/sessionDomain.ts';
import { optionalStudioChild, studioRef, syncStudioControlDisabled } from '@pages/studio/dom.ts';
import { hasHistoryImage } from '@pages/studio/mappers/historyPresentationDomain.ts';
import { areFilesAccessible, canCompareStudioOutput, canResolveStudioOutputForHandoff, isCancellable, isDeletable, isDeletionActive, isRenamable, jobOperation, singleProducedIndex } from '@pages/studio/mappers/jobPresentationDomain.ts';
import { isTaskTerminal } from '@pages/studio/mappers/jobStatusDomain.ts';
import { createHtmlFragment, replaceChildrenFromTrustedHtml } from '@core/dom/html.ts';
import { patchStudioControls } from '@pages/studio/rendering/keyedControlsWidget.ts';
import { cancellationControlState, roundButton } from '@pages/studio/rendering/studioMarkupDomain.ts';

const historyActionsMarkup = new WeakMap<HTMLElement, TrustedHtml>();
const historyActionStacks = new Map<string, TrustedHtml>();
const HISTORY_ACTION_STACK_LIMIT = 64;
const MENU_SELECTOR = '.page-actions__menu';

type HistoryCommand = 'edit' | 'upscale' | 'compare' | 'copy' | 'details' | 'files' | 'conversation';
const HISTORY_COMMAND_ORDER: Record<HistoryCommand, number> = { edit: 40, upscale: 50, compare: 60, copy: 70, details: 100, files: 110, conversation: 120 };

const historyCommand = (command: HistoryCommand, icon: IconName, label: string): TrustedHtml => roundButton(command === 'edit' ? 'edit' : 'neutral', icon, label, STUDIO_ACTIONS.jobMenuItem, { menuOrder: HISTORY_COMMAND_ORDER[command], attributes: uiAttributes({ 'data-menu-command': command }) });

const historyActions = (job: StudioJob, layout: StudioHistoryLayout, access: StudioAccess): TrustedHtml => {
    if (job.task?.imageUnavailable) return EMPTY_UI_HTML;
    const remove = isDeletable(job) || isDeletionActive(job) ? roundButton('delete', 'close', i18n.t('studio.job.delete'), STUDIO_ACTIONS.deleteHistory, { attributes: uiHtml`${uiAttributes({ disabled: !access.submit || !isDeletable(job), 'aria-description': !access.submit ? i18n.t('studio.blocking.notAllowed') : null })}` }) : EMPTY_UI_HTML;
    const stop = isCancellable(job) ? roundButton('stop', 'stop', i18n.t('studio.job.cancel'), STUDIO_ACTIONS.cancelHistory, { menuOrder: 10, attributes: uiHtml`${uiAttributes(cancellationControlState(access.rename, true))}` }) : EMPTY_UI_HTML;
    const readsFiles = access.readFiles && areFilesAccessible(job);
    const download = readsFiles && hasHistoryImage(job) ? roundButton('success', 'download', i18n.t('studio.tile.download'), STUDIO_ACTIONS.downloadHistory, { menuOrder: 80, strokeWidth: 1.25 }) : EMPTY_UI_HTML;
    const rename = isRenamable(job) ? roundButton('edit', 'rename', i18n.t('studio.job.rename'), STUDIO_ACTIONS.renameHistory, { menuOrder: 90, strokeWidth: 1, attributes: uiHtml`${uiAttributes({ disabled: !access.rename, 'aria-description': !access.rename ? i18n.t('studio.blocking.notAllowed') : null })}` }) : EMPTY_UI_HTML;
    const save = isRenamable(job) ? roundButton('success', 'check', i18n.t('common.save'), STUDIO_ACTIONS.saveTitle, { className: 'u-hidden' }) : EMPTY_UI_HTML;
    const settings = roundButton('settings', 'parameters', i18n.t('studio.recipe.useSettings'), STUDIO_ACTIONS.useHistorySettings, { menuOrder: 20 });
    const variations = jobOperation(job) !== 'image_upscale' && isTaskTerminal(job.task) && hasHistoryImage(job) ? roundButton('violet', 'replace', i18n.t('studio.recipe.variations'), STUDIO_ACTIONS.historyVariations, { menuOrder: 30 }) : EMPTY_UI_HTML;
    const cancel = isRenamable(job) ? roundButton('modal-close', 'close', i18n.t('common.cancel'), STUDIO_ACTIONS.cancelRename, { className: 'u-hidden' }) : EMPTY_UI_HTML;
    const imageIndex = readsFiles ? singleProducedIndex(job) : null;
    const imageActions = [];
    if (imageIndex !== null) {
        if (canResolveStudioOutputForHandoff(job, imageIndex)) imageActions.push(historyCommand('edit', 'edit', i18n.t('studio.tile.edit')), historyCommand('upscale', 'fullscreen', i18n.t('studio.tile.upscale')));
        if (canCompareStudioOutput(job, imageIndex)) imageActions.push(historyCommand('compare', 'image-compare', i18n.t('contentPreview.comparison.open')));
        imageActions.push(historyCommand('copy', 'copy', i18n.t('studio.jobMenu.copyImage')), historyCommand('files', 'folder', i18n.t('studio.jobMenu.showInFiles')));
    }
    const buttons = layout === 'cards' ? [remove, stop, settings, variations, cancel, rename, save] : [remove, stop, cancel, rename, save, settings, variations];
    buttons.push(...imageActions, historyCommand('details', 'info', i18n.t('studio.jobMenu.details')));
    if (job.task?.origin.type === 'chat' && job.task.origin.conversationId !== null) buttons.push(historyCommand('conversation', 'chat', i18n.t('studio.jobMenu.openConversation')));
    if (layout === 'list') buttons.push(download);
    const markup = joinUiHtml(buttons).html;
    const key = JSON.stringify([layout, i18n.t('header.actions.moreActions'), markup]);
    let stack = historyActionStacks.get(key);
    if (stack === undefined) {
        stack = toTrustedUiHtml(renderRoundActions(markup, layout === 'list' ? 'end' : 'start'));
        if (historyActionStacks.size >= HISTORY_ACTION_STACK_LIMIT) {
            const oldest = historyActionStacks.keys().next();
            if (!oldest.done) historyActionStacks.delete(oldest.value);
        }
        historyActionStacks.set(key, stack);
    }
    return layout === 'cards' ? uiHtml`${stack}${download}` : stack;
};

const patchHistoryControls = (host: HTMLElement, incoming: HTMLCollection): boolean =>
    patchStudioControls(host, incoming, (target, source) => {
        if (source.classList.contains('round-action-menu')) {
            const menu = optionalStudioChild(target, MENU_SELECTOR, HTMLElement);
            const incomingMenu = optionalStudioChild(source, MENU_SELECTOR, HTMLElement);
            if (menu !== null && incomingMenu !== null) return patchHistoryControls(menu, incomingMenu.children);
        }
        return syncStudioControlDisabled(target, source);
    });

const syncHistoryActions = (row: HTMLElement, job: StudioJob, layout: StudioHistoryLayout, access: StudioAccess): void => {
    const host = studioRef(row, 'actions');
    if (host === null) return;
    const markup = historyActions(job, layout, access);
    const previous = historyActionsMarkup.get(host);
    if (previous?.html === markup.html) return;
    if (previous === undefined) {
        replaceChildrenFromTrustedHtml({ element: host, html: markup });
        historyActionsMarkup.set(host, markup);
        return;
    }
    const active = host.ownerDocument.activeElement;
    const restoreFocus = active instanceof HTMLElement && host.contains(active);
    patchHistoryControls(host, createHtmlFragment({ documentRef: row.ownerDocument, html: markup.html }).children);
    historyActionsMarkup.set(host, markup);
    if (!restoreFocus) return;
    const activeAvailable = host.contains(active) && isAvailableFocusTarget(active);
    if (activeAvailable && active === host.ownerDocument.activeElement) return;
    const trigger = optionalStudioChild(host, '[data-round-action-trigger]', HTMLElement);
    const target = activeAvailable ? active : trigger !== null && isAvailableFocusTarget(trigger) ? trigger : optionalStudioChild(row, '.studio-history-open', HTMLElement);
    target?.focus({ preventScroll: true });
};

export { historyActions, syncHistoryActions };
