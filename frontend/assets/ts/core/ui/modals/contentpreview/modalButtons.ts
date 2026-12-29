/* SoAI - Shared UI modal buttons [frontend/assets/ts/core/ui/modals/contentpreview/modalButtons.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { renderModalFooterActionButton } from '@core/modals/footerButtons.ts';
import { joinUiHtml } from '@core/security/uiHtml.ts';
import { CONTENT_PREVIEW_ACTION_ATTR, CONTENT_PREVIEW_ACTIONS, CONTENT_PREVIEW_IMAGE_ACTION_ATTR } from '@core/ui/modals/contentpreview/constants.ts';
import { setControlDisabledState } from '@core/ui/controls/disabledState.ts';
import { dom } from '@core/dom/dom.ts';
import { createBusyDisabledToken, getBusyDisabledToken, setBusyDisabledState } from '@core/ui/controls/busyDisabledState.ts';
import { beginLoadingButton, clearLoadingButtonIfNeeded } from '@core/ui/loadingbuttons/service.ts';
import { requireContentPreviewCopyButton, requireContentPreviewDownloadButton, requireContentPreviewDrawOnImageButton, requireContentPreviewEditButton, requireContentPreviewEditInStudioButton, requireContentPreviewEditMenu, requireContentPreviewEnhanceButton, requireContentPreviewFooter, requireContentPreviewFooterCloseButton, requireContentPreviewHeaderCloseButton, requireContentPreviewHeaderColorContainer, requireContentPreviewOpenSourceButton, requireContentPreviewSaveButton, requireContentPreviewAttachButton, requireContentPreviewImageActions } from '@core/ui/modals/contentpreview/dom.ts';
import { supportsImageEditing, type ContentPreviewImageEditOptions } from '@core/ui/modals/contentpreview/imageEditOptions.ts';
import type { ContentPreviewButtonLabels, ContentPreviewOpenRequest, ContentPreviewTextRequest } from '@core/ui/modals/contentpreview/types.ts';
import { setTooltipText } from '@core/ui/tooltips/tooltipAttributes.ts';

type ContentPreviewButtons = {
    footerClose: HTMLButtonElement;
    headerClose: HTMLButtonElement;
    download: HTMLButtonElement;
    copy: HTMLButtonElement;
    attach: HTMLButtonElement;
    openSource: HTMLButtonElement;
    edit: HTMLButtonElement;
    editMenu: HTMLElement;
    imageEditOptions: readonly HTMLButtonElement[];
    save: HTMLButtonElement;
    enhance: HTMLButtonElement;
    imageActions: HTMLElement;
    colorContainer: HTMLElement;
    footer: HTMLElement;
    header: HTMLElement;
};

const resolveContentPreviewButtons = (modalRoot: HTMLElement): ContentPreviewButtons => {
    const footer = requireContentPreviewFooter(modalRoot);
    const header = dom.resolve('.prompt-modal-header', modalRoot);
    if (!(header instanceof HTMLElement)) {
        throw new Error('Content preview modal header is missing');
    }
    return {
        footerClose: requireContentPreviewFooterCloseButton(modalRoot),
        headerClose: requireContentPreviewHeaderCloseButton(modalRoot),
        download: requireContentPreviewDownloadButton(modalRoot),
        copy: requireContentPreviewCopyButton(modalRoot),
        attach: requireContentPreviewAttachButton(modalRoot),
        openSource: requireContentPreviewOpenSourceButton(modalRoot),
        edit: requireContentPreviewEditButton(modalRoot),
        editMenu: requireContentPreviewEditMenu(modalRoot),
        imageEditOptions: [requireContentPreviewEditInStudioButton(modalRoot), requireContentPreviewDrawOnImageButton(modalRoot)],
        save: requireContentPreviewSaveButton(modalRoot),
        enhance: requireContentPreviewEnhanceButton(modalRoot),
        imageActions: requireContentPreviewImageActions(modalRoot),
        colorContainer: requireContentPreviewHeaderColorContainer(modalRoot),
        footer,
        header
    };
};

const setButtonVisible = (button: HTMLElement, visible: boolean): void => {
    button.classList.toggle('u-hidden', !visible);
    button.setAttribute('aria-hidden', visible ? 'false' : 'true');
};

const setImageEditOptions = (modalRoot: HTMLElement, options: ContentPreviewImageEditOptions): void => {
    setButtonVisible(requireContentPreviewEditInStudioButton(modalRoot), options.studio);
    setButtonVisible(requireContentPreviewDrawOnImageButton(modalRoot), options.draw);
};

const setEditOpensMenu = (edit: HTMLButtonElement, opensMenu: boolean): void => {
    if (edit.hasAttribute('data-round-action-trigger') === opensMenu) return;
    edit.toggleAttribute('data-round-action-trigger', opensMenu);
    if (opensMenu) {
        edit.setAttribute('aria-haspopup', 'true');
        edit.setAttribute('aria-expanded', 'false');
        return;
    }
    edit.removeAttribute('aria-haspopup');
    edit.removeAttribute('aria-expanded');
};

const setButtonText = (button: HTMLButtonElement, label: string): void => {
    button.textContent = label;
    button.setAttribute('aria-label', label);
};

const setButtonTitle = (button: HTMLButtonElement, title: string): void => {
    setTooltipText(button, title);
};

const setIconButtonLabel = (button: HTMLButtonElement, label: string): void => {
    button.setAttribute('aria-label', label);
    setButtonTitle(button, label);
};

const applyButtonLabels = (modalRoot: HTMLElement, labels: ContentPreviewButtonLabels): void => {
    const buttons = resolveContentPreviewButtons(modalRoot);
    setButtonText(buttons.footerClose, labels.close);
    setButtonTitle(buttons.footerClose, labels.close);
    setIconButtonLabel(buttons.headerClose, labels.close);
    setButtonText(buttons.download, labels.download);
    setButtonTitle(buttons.download, labels.download);
    setButtonText(buttons.copy, labels.copy);
    setButtonTitle(buttons.copy, labels.copy);
    setButtonText(buttons.attach, labels.attach);
    setButtonTitle(buttons.attach, labels.attach);
    setButtonText(buttons.openSource, labels.openSource);
    setButtonTitle(buttons.openSource, labels.openSource);
    setButtonText(buttons.edit, labels.edit);
    setButtonTitle(buttons.edit, labels.edit);
    setButtonText(buttons.save, labels.save);
    setButtonTitle(buttons.save, labels.save);
    setButtonText(buttons.enhance, labels.enhance);
    setButtonTitle(buttons.enhance, labels.enhance);
};

const applyEditingUiState = (modalRoot: HTMLElement, request: ContentPreviewOpenRequest | null, nextEditing: boolean): void => {
    const buttons = resolveContentPreviewButtons(modalRoot);
    const textRequest = request?.type === 'text' ? request : null;
    const hasText = Boolean(textRequest?.baseline.content && textRequest.baseline.content.trim().length > 0);
    const hideEmptyTextActions = textRequest?.hideActionsWhenEmpty === true && !hasText;
    const editableImage = supportsImageEditing(request);
    const hasImageEditOption = editableImage && buttons.imageEditOptions.some((option) => !option.classList.contains('u-hidden'));
    const textEditing = nextEditing && textRequest !== null;
    modalRoot.classList.toggle('is-editing', textEditing);
    modalRoot.classList.toggle('content-preview-modal--editable-image', editableImage);
    modalRoot.classList.toggle('content-preview-modal--editing-image', editableImage && nextEditing);
    buttons.footer.classList.toggle('is-editing', textEditing);
    buttons.header.classList.toggle('is-editing', textEditing);

    if (request) {
        const closeLabel = nextEditing ? request.labels.cancel : request.labels.close;
        setButtonText(buttons.footerClose, closeLabel);
        setButtonTitle(buttons.footerClose, closeLabel);
        setIconButtonLabel(buttons.headerClose, closeLabel);
    }

    const hasColorToolkit = request?.type === 'text' && request.colorToolkit != null;
    const colorVisible = Boolean(hasColorToolkit && nextEditing);
    buttons.colorContainer.classList.toggle('u-hidden', !colorVisible);
    buttons.colorContainer.setAttribute('aria-hidden', colorVisible ? 'false' : 'true');
    if (textRequest) setControlDisabledState(buttons.edit, false);
    setEditOpensMenu(buttons.edit, request?.type === 'image');
    setButtonVisible(buttons.editMenu, Boolean(!nextEditing && (textRequest?.editable || hasImageEditOption)));
    setButtonVisible(buttons.save, Boolean(nextEditing && request?.type === 'text' && request.editable));
    setButtonVisible(buttons.enhance, Boolean(!nextEditing && textRequest?.enhance && !hideEmptyTextActions));
    setButtonVisible(buttons.download, Boolean(!nextEditing && request?.onRequestDownload && !hideEmptyTextActions));
    setButtonVisible(buttons.copy, Boolean(!nextEditing && textRequest?.onRequestCopy && !hideEmptyTextActions));
    setButtonVisible(buttons.attach, Boolean(!nextEditing && request?.onRequestAttach));
    setButtonVisible(buttons.openSource, Boolean(!nextEditing && request?.openSourceUrl));
    const imageActions = !nextEditing && request?.type === 'image' ? (request.imageActions ?? []) : [];
    dom.setHTML(buttons.imageActions, joinUiHtml(imageActions.map((action) => renderModalFooterActionButton({ text: action.label, variant: action.variant, attributes: { [CONTENT_PREVIEW_ACTION_ATTR]: CONTENT_PREVIEW_ACTIONS.IMAGE_ACTION, [CONTENT_PREVIEW_IMAGE_ACTION_ATTR]: action.id } }))));
};

const applyTextEmptyDisableState = (modalRoot: HTMLElement, request: ContentPreviewTextRequest): void => {
    const buttons = resolveContentPreviewButtons(modalRoot);
    const hasText = Boolean(request.baseline.content && request.baseline.content.trim().length > 0);
    const disableCopy = request.disableCopyWhenEmpty && !hasText;
    const disableDownload = request.disableDownloadWhenEmpty && !hasText;
    buttons.copy.disabled = disableCopy;
    setButtonTitle(buttons.copy, disableCopy ? request.labels.emptyCopyTitle : request.labels.copy);
    buttons.download.disabled = disableDownload;
    setButtonTitle(buttons.download, disableDownload ? request.labels.emptyDownloadTitle : request.labels.download);
    const enhanceConfig = request.enhance;
    if (enhanceConfig) {
        const enabled = enhanceConfig.isEnabledForBaseline(request.baseline);
        buttons.enhance.disabled = !enabled;
        if (!enabled && enhanceConfig.disabledTitle) {
            setButtonTitle(buttons.enhance, enhanceConfig.disabledTitle);
        }
    } else {
        buttons.enhance.disabled = false;
    }
};

const applyBusyState = (modalRoot: HTMLElement, busy: boolean): void => {
    const buttons = resolveContentPreviewButtons(modalRoot);

    if (busy) {
        setBusyDisabledState(buttons.footerClose, { isBusy: true, reuseExistingToken: true, createToken: createBusyDisabledToken, spinner: 'none' });
        setBusyDisabledState(buttons.headerClose, { isBusy: true, reuseExistingToken: true, createToken: createBusyDisabledToken, spinner: 'none' });
        beginLoadingButton(buttons.save);
        return;
    }

    const footerCloseToken = getBusyDisabledToken(buttons.footerClose);
    if (footerCloseToken) {
        setBusyDisabledState(buttons.footerClose, { isBusy: false, token: footerCloseToken });
    }
    const headerCloseToken = getBusyDisabledToken(buttons.headerClose);
    if (headerCloseToken) {
        setBusyDisabledState(buttons.headerClose, { isBusy: false, token: headerCloseToken });
    }
    clearLoadingButtonIfNeeded(buttons.save);
};

export { applyBusyState, applyButtonLabels, applyEditingUiState, applyTextEmptyDisableState, setImageEditOptions };
