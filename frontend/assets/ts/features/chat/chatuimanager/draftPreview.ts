/* SoAI - Composer draft preview ordering, overflow and modal lifecycle [frontend/assets/ts/features/chat/chatuimanager/draftPreview.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { deferUntilPresenceExitsSettle } from '@core/animations/presence/public.ts';
import { captureReorderMotion } from '@core/animations/reorderMotion.ts';
import { parsePositiveCssPixelValue } from '@core/dom/attributes.ts';
import { dom } from '@core/dom/dom.ts';
import { createElementResolver } from '@core/dom/elementResolver.ts';
import { isAvailableFocusTarget } from '@core/dom/focusTarget.ts';
import { getComputedStyleStrict } from '@core/environment/public.ts';
import { i18n } from '@core/i18n/index.ts';
import { measureLayoutBox } from '@core/layout/elementGeometry.ts';
import { MODAL_HEADER_CLOSE_SELECTOR } from '@core/modals/headerButtons.ts';
import type { ModalPresenterApi } from '@core/modals/modalPresenter.ts';
import { runModalSession } from '@core/modals/modalSession.ts';
import { modalUiSelector } from '@core/modals/uiIds.ts';
import { uiAttr, uiHtml, uiText } from '@core/security/uiHtml.ts';
import { prepareAttachmentThumbnailLifecycles } from '@features/chat/attachments/chatImageLoadLifecycle.ts';
import { CHAT_ACTIONS } from '@features/chat/chatActionIds.ts';
import { ATTACHMENT_UI_ID_ATTRIBUTE, reconcileAttachmentPreview, type AttachmentPreviewEntry } from '@features/chat/chatuimanager/attachmentPreviewReconciler.ts';
import { fileCard } from '@features/chat/chatuimanager/peopleAttachments.ts';
import { getComposerInput, getElement, setElementVisibility } from '@features/chat/chatuimanager/dom.ts';
import type { ChatUIManagerContext } from '@features/chat/chatuimanager/types.ts';
import { CHAT_DRAFT_PREVIEW_MODAL_ID } from '@features/chat/modals/constants.ts';

const ITEMS_SELECTOR = '.chat-draft-items';
const OVERFLOW_SELECTOR = '.chat-draft-overflow-trigger';

const resolveDraftEntries = (context: ChatUIManagerContext): AttachmentPreviewEntry[] => {
    const draft = context.dependencies.session.privateDraft?.();
    if (draft) return draft.signal.aborted ? [] : [...draft.composer.files].reverse().map((file) => ({ id: file.id, html: fileCard(file, true) }));
    return [...context.state.draftAttachmentEntries, ...context.state.draftPromptEntries].sort((first, second) => second.addedAtMs - first.addedAtMs);
};

const measureVisibleCardCount = (tray: HTMLElement, total: number): number => {
    const parent = tray.parentElement;
    const sizing = parent === null ? null : dom.resolve('.chat-draft-sizing', parent);
    if (!(sizing instanceof HTMLElement)) throw new Error('Missing composer draft sizing element');
    const card = sizing.firstElementChild;
    const overflow = sizing.lastElementChild;
    if (!(card instanceof HTMLElement) || !(overflow instanceof HTMLElement) || card === overflow) throw new Error('Missing composer draft sizing probes');
    const available = measureLayoutBox(sizing).width;
    const cardWidth = measureLayoutBox(card).width;
    const gap = parsePositiveCssPixelValue(getComputedStyleStrict(sizing).columnGap, 0);
    if (available <= 0 || (cardWidth > 0 && total * (cardWidth + gap) <= available + gap + 0.5)) return total;
    const overflowWidth = measureLayoutBox(overflow).width;
    if (cardWidth <= 0) return 0;
    return Math.max(0, Math.floor((available - overflowWidth + 0.5) / (cardWidth + gap)));
};

const renderOverflow = (hiddenCount: number): AttachmentPreviewEntry => {
    const label = `${i18n.t('chat.attachments.showMore')} · ${i18n.plural('chat.attachments.overflowHidden', hiddenCount, { count: hiddenCount })}`;
    return {
        id: 'draft-overflow',
        html: uiHtml`<button type="button" class="chat-draft-overflow-trigger ui-button ui-variant-neutral" data-action="${uiAttr(CHAT_ACTIONS.OPEN_DRAFT_PREVIEW)}" aria-label="${uiAttr(label)}" data-tooltip="${uiAttr(label)}" aria-haspopup="dialog"><span dir="ltr" aria-hidden="true">${uiText(`+${String(hiddenCount)}`)}</span></button>`
    };
};

const restoreDraftFocus = (list: HTMLElement, fallback: HTMLElement | null, focused: Element | null, rowId: string | null, action: string | null, targetStillVisible: boolean): void => {
    if (!(focused instanceof HTMLElement) || rowId === null || (focused.isConnected && focused === dom.getActiveElement() && targetStillVisible)) return;
    const row = Array.from(list.children).find((element) => element.getAttribute(ATTACHMENT_UI_ID_ATTRIBUTE) === rowId);
    const actions = row === undefined ? [] : dom.resolveAll('button[data-action]:enabled', row);
    const replacement = targetStillVisible ? (actions.find((button) => button.getAttribute('data-action') === action) ?? actions[0]) : null;
    const target = [replacement, dom.resolve(OVERFLOW_SELECTOR, list), fallback].find((candidate) => candidate instanceof HTMLElement && isAvailableFocusTarget(candidate));
    if (target instanceof HTMLElement) target.focus({ preventScroll: true });
};

const renderDraftEntries = (context: ChatUIManagerContext, list: HTMLElement, entries: readonly AttachmentPreviewEntry[], animate: boolean, focusFallback: HTMLElement | null): void => {
    const focused = dom.getActiveElement();
    const focusedRow = focused !== null && list.contains(focused) ? focused.closest(`[${ATTACHMENT_UI_ID_ATTRIBUTE}]`) : null;
    const focusedId = focusedRow?.getAttribute(ATTACHMENT_UI_ID_ATTRIBUTE) ?? null;
    const focusedAction = focused?.getAttribute('data-action') ?? null;
    const motion = animate ? captureReorderMotion(list, (row) => row.getAttribute(ATTACHMENT_UI_ID_ATTRIBUTE), [], ':scope > :not([inert])') : null;
    const result = reconcileAttachmentPreview(context, list, entries, animate);
    if (result.thumbnailsChanged) prepareAttachmentThumbnailLifecycles(list);
    if (result.structureChanged) motion?.play();
    if (focusedId !== null)
        restoreDraftFocus(
            list,
            focusFallback,
            focused,
            focusedId,
            focusedAction,
            entries.some(({ id }) => id === focusedId)
        );
};

const closeDraftPreviewModal = (context: ChatUIManagerContext, reason: string, restoreFocus: boolean): void => {
    const session = context.state.draftPreviewModal;
    if (session === null) return;
    session.close(reason, { force: true, restoreFocus, replacementFocusTarget: getComposerInput(context) ?? undefined });
};

const updateDraftPreview = (context: ChatUIManagerContext): void => {
    const tray = getElement(context, 'preview');
    if (tray === null) return;
    const list = createElementResolver(tray, 'Composer draft tray').requireHTMLElement(ITEMS_SELECTOR);
    const entries = resolveDraftEntries(context);

    const alreadyVisible = !tray.classList.contains('u-hidden');
    if (entries.length === 0) {
        if (alreadyVisible) {
            if (tray.contains(dom.getActiveElement())) getComposerInput(context)?.focus({ preventScroll: true });
            setElementVisibility(context, 'preview', false);
            const clearHiddenDraft = (): void => {
                if (tray.classList.contains('u-hidden')) reconcileAttachmentPreview(context, list, []);
            };
            queueMicrotask(() => {
                if (!deferUntilPresenceExitsSettle(tray, clearHiddenDraft)) clearHiddenDraft();
            });
        }
    } else {
        const count = measureVisibleCardCount(tray, entries.length);
        const visible = count < entries.length ? [...entries.slice(0, count), renderOverflow(entries.length - count)] : entries;
        renderDraftEntries(context, list, visible, alreadyVisible, getComposerInput(context));
        if (!alreadyVisible) setElementVisibility(context, 'preview', true);
    }

    const modal = context.state.draftPreviewModal;
    if (modal === null) return;
    if (entries.length === 0 || modal.conversationId !== context.dependencies.session.getCurrentConversationId()) {
        closeDraftPreviewModal(context, 'draft-items-unavailable', true);
        return;
    }
    renderDraftEntries(context, modal.list, entries, false, modal.closeButton);
};

const openDraftPreviewModal = async (context: ChatUIManagerContext, resolvePresenter: () => ModalPresenterApi): Promise<void> => {
    const conversationId = context.dependencies.session.getCurrentConversationId();
    const entries = resolveDraftEntries(context);
    if (entries.length === 0 || context.state.draftPreviewModal !== null) return;
    await runModalSession({
        owner: context.dependencies.owner,
        presenter: resolvePresenter(),
        modalId: CHAT_DRAFT_PREVIEW_MODAL_ID,
        focusRestoreFallback: getComposerInput(context) ?? undefined,
        initialResult: undefined,
        initialize: ({ modal, close }) => {
            if (conversationId !== context.dependencies.session.getCurrentConversationId()) {
                close('conversation-changed', { force: true, restoreFocus: false });
                return { dispose: () => {} };
            }
            const resolver = createElementResolver(modal, 'Composer draft items dialog');
            const list = resolver.requireHTMLElement(modalUiSelector(CHAT_DRAFT_PREVIEW_MODAL_ID, 'items'));
            const closeButton = resolver.requireHTMLElement(MODAL_HEADER_CLOSE_SELECTOR);
            const session = { conversationId, list, close, closeButton };
            renderDraftEntries(context, list, resolveDraftEntries(context), false, closeButton);
            context.state.draftPreviewModal = session;
            return {
                dispose: () => {
                    if (context.state.draftPreviewModal !== session) return;
                    context.state.draftPreviewModal = null;
                    reconcileAttachmentPreview(context, list, []);
                }
            };
        }
    });
};

export { closeDraftPreviewModal, openDraftPreviewModal, updateDraftPreview };
