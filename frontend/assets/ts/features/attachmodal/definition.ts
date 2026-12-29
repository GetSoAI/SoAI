/* SoAI - Chat composer attach modal definition [frontend/assets/ts/features/attachmodal/definition.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { ATTACH_MODAL_ID } from '@features/attachmodal/constants.ts';

import { ATTACH_MODAL_TABS, type AttachModalTab } from '@features/attachmodal/contracts.ts';
import { renderLabelAttributes, type TrustedHtml } from '@core/security/public.ts';
import { i18n } from '@core/i18n/index.ts';
import { renderFileBrowserNavigation, renderFileBrowserNavigationButton, renderFileBrowserToolbar } from '@core/fileexplorerbrowser/addressBarMarkup.ts';
import { renderModalFooterActionButton, renderModalFooterCloseButton } from '@core/modals/footerButtons.ts';
import { MODAL_HEADER_CLOSE_SELECTOR } from '@core/modals/headerButtons.ts';
import type { ModalDefinition } from '@core/modals/modalPresenter.ts';
import type { ModalCreationOptions } from '@core/modals/types.ts';
import { createModalElement } from '@core/modals/scaffoldDom.ts';
import { renderModalBody, renderModalTabIntro, renderModalTabPanel, renderSplitModalFooter, renderStandardModalHeader } from '@core/modals/scaffold.ts';
import { modalUiId } from '@core/modals/uiIds.ts';
import { joinUiHtml, uiAttr, uiHtml } from '@core/security/uiHtml.ts';
import { getIconSync } from '@core/ui/icons/iconservice/public.ts';
import { renderSearchField } from '@core/ui/searchField.ts';
import { renderIconSlot } from '@core/ui/icons/view.ts';
import type { IconName } from '@core/ui/icons/iconRegistry.generated.ts';
import { renderFileDropArea } from '@core/ui/fileDropArea.ts';
import { renderFieldErrorMarkup } from '@core/ui/forms/fieldError.ts';
import { ATTACH_MODAL_ACTIONS } from '@features/attachmodal/actions.ts';

const renderAttachModalTabs = (modalId: string) => {
    return uiHtml`<div id="${uiAttr(modalUiId(modalId, 'tabs'))}" class="chat-attach-modal-tabs"></div>`;
};

const renderTabHeader = (title: string, subtitle: string) => renderModalTabIntro({ title, description: subtitle });

const renderUnifiedAttachDropzone = (modalId: string, token: string, action: string, title: string, hint: string, imagesOnly = false) => {
    return renderFileDropArea({
        id: modalUiId(modalId, token),
        action,
        title,
        hint,
        icons: imagesOnly ? ['file-image'] : ['file-generic', 'file-image', 'file-audio', 'file-video', 'code', 'folder', 'folder-archive']
    });
};

const renderAttachActionButton = (modalId: string, token: string, action: string, label: string) => {
    return renderModalFooterActionButton({ id: modalUiId(modalId, token), action, text: label, className: 'ui-file-drop-action-button' });
};

const renderAttachActionRow = (buttons: readonly TrustedHtml[]) => joinUiHtml(buttons);

const renderRemoveAllButton = (modalId: string, tokenPrefix: string) => {
    const label = i18n.t('chat.attachModal.removeAll');
    return renderModalFooterActionButton({ id: modalUiId(modalId, `${tokenPrefix}-remove-all`), action: ATTACH_MODAL_ACTIONS.REMOVE_ALL, text: label, variant: 'danger', className: 'ui-file-drop-action-button', disabled: true, attributes: { hidden: true } });
};

const renderDraftAttachmentStatus = (modalId: string, tokenPrefix: string) => uiHtml`<div id="${uiAttr(modalUiId(modalId, `${tokenPrefix}-status`))}" class="configuration-hint u-hidden inline-loading-status chat-attach-draft-attachment-status"></div>`;

const renderDraftAttachmentCollection = (modalId: string, tokenPrefix: string) => uiHtml`<div id="${uiAttr(modalUiId(modalId, `${tokenPrefix}-summary`))}" class="configuration-hint u-hidden chat-attach-draft-attachment-summary"></div><div id="${uiAttr(modalUiId(modalId, `${tokenPrefix}-list`))}" class="chat-attach-draft-attachment-list ui-modal-grid u-hidden"></div>`;

const renderUploadPane = (modalId: string, options: AttachDefinitionOptions) => {
    const imagesOnly = options.imagesOnly === true;
    const uploadLabel = imagesOnly ? options.title() : i18n.t('chat.attachModal.uploadFileButton');
    return renderModalTabPanel({
        id: modalUiId(modalId, 'pane-upload'),
        labelledBy: modalUiId(modalId, 'tab-upload'),
        active: true,
        content: uiHtml`
            ${imagesOnly ? '' : renderTabHeader(i18n.t('chat.attachModal.uploadTitle'), i18n.t('chat.attachModal.uploadSubtitle'))}
            ${renderDraftAttachmentStatus(modalId, 'upload')}
            ${renderUnifiedAttachDropzone(modalId, 'dropzone', ATTACH_MODAL_ACTIONS.CHOOSE_UPLOAD, imagesOnly ? uploadLabel : i18n.t('chat.attachModal.uploadDropTitle'), imagesOnly ? options.description() : i18n.t('chat.attachModal.dropzoneHint'), imagesOnly)}
            <div class="ui-file-drop-actions" data-modal-localize="text">
                ${renderAttachActionRow([renderAttachActionButton(modalId, 'upload-file-button', ATTACH_MODAL_ACTIONS.CHOOSE_FILE, uploadLabel), renderModalFooterActionButton({ id: modalUiId(modalId, 'upload-folder-button'), action: ATTACH_MODAL_ACTIONS.CHOOSE_FOLDER, text: i18n.t('chat.attachModal.uploadFolderButton'), className: 'ui-file-drop-action-button', attributes: { hidden: imagesOnly } }), renderRemoveAllButton(modalId, 'upload')])}
            </div>
            ${renderDraftAttachmentCollection(modalId, 'upload')}
        `
    });
};

const renderCameraStage = (modalId: string) => {
    return uiHtml`<div id="${uiAttr(modalUiId(modalId, 'camera-stage'))}" class="chat-attach-modal-camera-stage">
        <video id="${uiAttr(modalUiId(modalId, 'camera-video'))}" class="chat-attach-modal-camera-video" autoplay playsinline muted></video>
        <canvas id="${uiAttr(modalUiId(modalId, 'camera-canvas'))}" class="chat-attach-modal-camera-canvas" hidden></canvas>
        <div id="${uiAttr(modalUiId(modalId, 'camera-status'))}" class="chat-attach-modal-camera-status" aria-live="polite" data-modal-localize="text">${i18n.t('chat.attachModal.cameraPreparing')}</div>
    </div>`;
};

const renderCameraButton = (modalId: string, token: string, action: string, label: string, iconName: IconName, className = '') => {
    const classNames = className ? `chat-attach-camera-control chat-attach-camera-control-${token} ${className}` : `chat-attach-camera-control chat-attach-camera-control-${token}`;
    return uiHtml`<button id="${uiAttr(modalUiId(modalId, token))}" class="${uiAttr(classNames)}" type="button" aria-label="${uiAttr(label)}" data-tooltip="${uiAttr(label)}" data-action="${uiAttr(action)}" data-modal-localize="aria-label data-tooltip"><span class="chat-attach-camera-control-icon" aria-hidden="true">${getIconSync(iconName, { size: 18, strokeWidth: 2 })}</span><span class="visually-hidden" data-modal-localize="text">${label}</span></button>`;
};

const renderCameraShutterButton = (modalId: string) => {
    const label = i18n.t('chat.attachModal.cameraShutter');
    return uiHtml`<button id="${uiAttr(modalUiId(modalId, 'camera-shutter'))}" class="chat-attach-camera-control chat-attach-camera-control-camera-shutter chat-attach-camera-shutter" type="button" aria-label="${uiAttr(label)}" data-tooltip="${uiAttr(label)}" data-action="${uiAttr(ATTACH_MODAL_ACTIONS.CAMERA_SHUTTER)}" data-modal-localize="aria-label data-tooltip"><span class="chat-attach-camera-shutter-core" aria-hidden="true"></span><span class="visually-hidden" data-modal-localize="text">${label}</span></button>`;
};

const renderCameraPane = (modalId: string) => {
    return renderModalTabPanel({
        id: modalUiId(modalId, 'pane-camera'),
        labelledBy: modalUiId(modalId, 'tab-camera'),
        className: 'chat-attach-modal-camera',
        content: uiHtml`
            ${renderTabHeader(i18n.t('chat.attachModal.cameraTitle'), i18n.t('chat.attachModal.cameraSubtitle'))}
            ${renderCameraStage(modalId)}
            <div class="chat-attach-modal-camera-controls">
                <div class="chat-attach-modal-camera-control-row" data-modal-localize="text">
                    ${renderCameraButton(modalId, 'camera-switch', ATTACH_MODAL_ACTIONS.CAMERA_SWITCH, i18n.t('chat.attachModal.cameraSwitch'), 'camera')}
                    ${renderCameraShutterButton(modalId)}
                    ${renderCameraButton(modalId, 'camera-retake', ATTACH_MODAL_ACTIONS.CAMERA_RETAKE, i18n.t('chat.attachModal.cameraRetake'), 'refresh')}
                    ${renderCameraButton(modalId, 'camera-use', ATTACH_MODAL_ACTIONS.CAMERA_USE, i18n.t('chat.attachModal.cameraUse'), 'check')}
                </div>
            </div>
            <div class="chat-attach-modal-camera-drafts">${renderDraftAttachmentStatus(modalId, 'camera')}${renderDraftAttachmentCollection(modalId, 'camera')}<div class="ui-file-drop-actions">${renderRemoveAllButton(modalId, 'camera')}</div></div>
        `
    });
};

const renderBrowsePane = (modalId: string) => {
    const searchLabel = i18n.t('chat.attachModal.searchLabel');
    const folderLabel = i18n.t('chat.configuration.filesFolder.currentLabel');
    const changeLabel = i18n.t('chat.configuration.filesFolder.changeButton');
    const addressField = uiHtml`
        <div class="file-explorer-address-bar__field ui-inline-action-field">
            <input dir="ltr" type="text" id="${uiAttr(modalUiId(modalId, 'browse-workspace-path'))}" class="form-input attachment-browser-path" readonly aria-label="${uiAttr(folderLabel)}" data-modal-localize="aria-label">
            <button type="button" id="${uiAttr(modalUiId(modalId, 'browse-workspace-change-btn'))}" class="ui-inline-action-field__button" data-action="${uiAttr(ATTACH_MODAL_ACTIONS.BROWSE_CHANGE_WORKSPACE_PATH)}" ${renderLabelAttributes(changeLabel)}>
                ${renderIconSlot(getIconSync('folder', { size: 18, strokeWidth: 1.5 }), { className: 'ui-inline-action-field__icon' })}
            </button>
        </div>
    `;
    const toolbar = renderFileBrowserToolbar({
        label: i18n.t('common.folderPicker.addressBar'),
        addressField,
        navigation: joinUiHtml([
            renderFileBrowserNavigation({
                idPrefix: modalId,
                actions: { navigatePrevious: ATTACH_MODAL_ACTIONS.BROWSE_PREVIOUS, navigateNext: ATTACH_MODAL_ACTIONS.BROWSE_NEXT, navigateUp: ATTACH_MODAL_ACTIONS.BROWSE_UP, navigateHome: ATTACH_MODAL_ACTIONS.BROWSE_HOME },
                labels: { previous: i18n.t('fileExplorer.actions.previous'), next: i18n.t('fileExplorer.actions.next'), up: i18n.t('fileExplorer.actions.up'), home: i18n.t('common.folderPicker.home') },
                getIconSync
            }),
            renderFileBrowserNavigationButton({ id: modalUiId(modalId, 'refresh'), action: ATTACH_MODAL_ACTIONS.BROWSE_REFRESH, label: i18n.t('common.folderPicker.refresh'), icon: 'refresh', disabled: true }, getIconSync)
        ]),
        searchContent: renderSearchField({ inputId: modalUiId(modalId, 'search'), placeholder: i18n.t('chat.attachModal.searchPlaceholder'), attributes: uiHtml` aria-label="${uiAttr(searchLabel)}" data-modal-localize="placeholder aria-label"` })
    });
    return renderModalTabPanel({
        id: modalUiId(modalId, 'pane-browse'),
        labelledBy: modalUiId(modalId, 'tab-browse'),
        className: 'chat-attach-browse-pane',
        pageScope: 'fileExplorer',
        content: uiHtml`
            <div class="attachment-browser-panel file-browser-panel">
                ${toolbar}
                <div id="${uiAttr(modalUiId(modalId, 'browse-layout'))}" class="file-explorer-layout" data-view-mode="list">
                    <div id="${uiAttr(modalUiId(modalId, 'results'))}" class="file-explorer-card file-explorer-table-wrap chat-attach-modal-results" aria-live="polite"></div>
                </div>
            </div>
            ${renderDraftAttachmentStatus(modalId, 'browse')}
            ${renderDraftAttachmentCollection(modalId, 'browse')}
            <div class="ui-file-drop-actions">${renderRemoveAllButton(modalId, 'browse')}</div>
        `
    });
};

const renderSoaiLinkPane = (modalId: string, description: string) => {
    const inputLabel = i18n.t('chat.attachModal.soaiLinkInputLabel');
    return renderModalTabPanel({
        id: modalUiId(modalId, 'pane-soai-link'),
        labelledBy: modalUiId(modalId, 'tab-soai-link'),
        className: 'chat-attach-modal-soai-link',
        content: uiHtml`
            ${renderTabHeader(i18n.t('chat.attachModal.soaiLinkTitle'), description)}
            ${renderDraftAttachmentStatus(modalId, 'soai-link')}
            <label class="visually-hidden" for="${uiAttr(modalUiId(modalId, 'soai-link-input'))}" data-modal-localize="text">${inputLabel}</label>
            <textarea id="${uiAttr(modalUiId(modalId, 'soai-link-input'))}" class="chat-attach-modal-soai-link-input" aria-label="${uiAttr(inputLabel)}" placeholder="${uiAttr(i18n.t('chat.attachModal.soaiLinkPlaceholder'))}" rows="5" data-modal-localize="placeholder aria-label"></textarea>
            ${renderFieldErrorMarkup(modalUiId(modalId, 'soai-link-error'))}
            ${renderDraftAttachmentCollection(modalId, 'soai-link')}
            <div class="ui-file-drop-actions">${renderRemoveAllButton(modalId, 'soai-link')}</div>
        `
    });
};

const renderKnowledgeSecondaryAction = (modalId: string, token: string, action: string, label: string, disabled = false, initiallyHidden = false) => {
    return renderModalFooterActionButton({ id: modalUiId(modalId, token), action, text: label, className: 'ui-file-drop-action-button', disabled, ...(initiallyHidden ? { attributes: { hidden: true } } : {}) });
};

const renderKnowledgePane = (modalId: string) => {
    return renderModalTabPanel({
        id: modalUiId(modalId, 'pane-knowledge'),
        labelledBy: modalUiId(modalId, 'tab-knowledge'),
        className: 'chat-attach-modal-knowledge',
        content: uiHtml`
            ${renderTabHeader(i18n.t('chat.attachModal.knowledgeTitle'), i18n.t('chat.attachModal.knowledgeSubtitle'))}
            <input type="file" id="${uiAttr(modalUiId(modalId, 'knowledge-document-input'))}" class="u-hidden chat-attach-knowledge-document-input" multiple>
            <input type="file" id="${uiAttr(modalUiId(modalId, 'knowledge-folder-input'))}" class="u-hidden chat-attach-knowledge-folder-input" webkitdirectory directory multiple>
            ${renderUnifiedAttachDropzone(modalId, 'knowledge-dropzone', ATTACH_MODAL_ACTIONS.CHOOSE_KNOWLEDGE_UPLOAD, i18n.t('chat.attachModal.knowledgeDropTitle'), i18n.t('chat.attachModal.knowledgeDropHint'))}
            <div class="ui-file-drop-actions" data-modal-localize="text">
                ${renderAttachActionRow([renderAttachActionButton(modalId, 'knowledge-file-button', ATTACH_MODAL_ACTIONS.ATTACH_DOCUMENTS, i18n.t('chat.attachModal.uploadFileButton')), renderAttachActionButton(modalId, 'knowledge-folder-button', ATTACH_MODAL_ACTIONS.ATTACH_FOLDER, i18n.t('chat.attachModal.uploadFolderButton')), renderKnowledgeSecondaryAction(modalId, 'knowledge-import', ATTACH_MODAL_ACTIONS.KNOWLEDGE_IMPORT, i18n.t('chat.attachModal.knowledgeImportButton')), renderKnowledgeSecondaryAction(modalId, 'knowledge-reindex', ATTACH_MODAL_ACTIONS.KNOWLEDGE_REINDEX, i18n.t('chat.configuration.knowledge.reindex'), true, true), renderRemoveAllButton(modalId, 'knowledge')])}
            </div>
            <div id="${uiAttr(modalUiId(modalId, 'knowledge-progress'))}" class="rag-upload-progress chat-attach-knowledge-progress"></div>
            <div id="${uiAttr(modalUiId(modalId, 'knowledge-summary'))}" class="configuration-hint rag-documents-summary u-hidden inline-loading-status chat-attach-knowledge-summary"></div>
            <div id="${uiAttr(modalUiId(modalId, 'knowledge-documents-list'))}" class="rag-documents-list chat-attach-knowledge-documents-list ui-modal-grid" data-presence-morph></div>
        `
    });
};

const renderAttachModalBody = (modalId: string, tabs: readonly AttachModalTab[], options: AttachDefinitionOptions) => {
    return uiHtml`<div class="chat-attach-modal-body">${options.notice ?? ''}${tabs.includes('upload') ? renderUploadPane(modalId, options) : ''}${tabs.includes('camera') ? renderCameraPane(modalId) : ''}${tabs.includes('browse') ? renderBrowsePane(modalId) : ''}${tabs.includes('soaiLink') ? renderSoaiLinkPane(modalId, options.linkDescription?.() ?? i18n.t('chat.attachModal.soaiLinkSubtitle')) : ''}${tabs.includes('knowledge') ? renderKnowledgePane(modalId) : ''}</div>`;
};

const renderAttachModalFooterActions = (modalId: string) => {
    return joinUiHtml([renderModalFooterActionButton({ id: modalUiId(modalId, 'browse-preview'), action: ATTACH_MODAL_ACTIONS.BROWSE_PREVIEW, text: i18n.t('chat.attachModal.browsePreview'), disabled: true, attributes: { hidden: true } }), renderModalFooterActionButton({ id: modalUiId(modalId, 'browse-attach'), action: ATTACH_MODAL_ACTIONS.BROWSE_ATTACH, text: i18n.t('chat.attachModal.browseAttach'), variant: 'accent', disabled: true, attributes: { hidden: true } })]);
};

interface AttachDefinitionOptions {
    readonly modalId: string;
    readonly scope: string;
    title(): string;
    description(): string;
    linkDescription?(): string;
    readonly imagesOnly?: boolean;
    readonly notice?: TrustedHtml;
}

const createAttachModalDefinition = (
    tabs: readonly AttachModalTab[] = ATTACH_MODAL_TABS,
    options: AttachDefinitionOptions = {
        modalId: ATTACH_MODAL_ID,
        scope: 'chat',
        title: () => i18n.t('chat.attachModal.title'),
        description: () => i18n.t('common.modalDescriptions.chatAttach')
    }
): ModalDefinition => {
    const { modalId } = options;
    return {
        id: modalId,
        layout: 'xl',
        initialFocusSelector: MODAL_HEADER_CLOSE_SELECTOR,
        createElement: (_options: ModalCreationOptions): HTMLElement => {
            const titleId = modalUiId(modalId, 'title');
            const closeLabel = i18n.t('common.close');
            const header = renderStandardModalHeader({
                modalId,
                title: options.title(),
                description: options.description(),
                closeLabel,
                titleId,
                sections: renderAttachModalTabs(modalId)
            });
            const body = renderModalBody(renderAttachModalBody(modalId, tabs, options));
            const footer = renderSplitModalFooter({
                left: renderModalFooterCloseButton({ modalId, text: closeLabel }),
                right: tabs.includes('browse') ? renderAttachModalFooterActions(modalId) : undefined,
                className: 'chat-attach-modal-footer'
            });
            return createModalElement({
                id: modalId,
                rootAttributes: { 'data-page-scope': options.scope },
                header,
                body,
                footer
            });
        }
    };
};

export { createAttachModalDefinition };
