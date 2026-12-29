/* SoAI - Models modal markup builders [frontend/assets/ts/features/models/modals/markup.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { toTrustedUiHtml, type TrustedHtml } from '@core/security/public.ts';
import { i18n } from '@core/i18n/index.ts';
import { modalUiId } from '@core/modals/uiIds.ts';
import { uiAttr, uiHtml, uiText } from '@core/security/uiHtml.ts';
import { renderStandardDropdownSelectControl } from '@core/ui/dropdown/selectControl.ts';
import { renderRequiredFieldMarker } from '@core/ui/forms/requiredMarker.ts';

import { EDIT_MODEL_MODAL_ACTION_COPY_SOURCE, EDIT_MODEL_MODAL_ACTION_DELETE, EDIT_MODEL_MODAL_ACTION_EDIT_PARAMETERS, EDIT_MODEL_MODAL_ACTION_RENAME, EDIT_MODEL_MODAL_ACTION_TEST_MODEL, EDIT_MODEL_MODAL_ACTION_TOGGLE_ENABLED, EDIT_MODEL_MODAL_ACTION_VIEW_INFO, MODELS_EDIT_MODEL_MODAL_ID, MODELS_PROVIDERS_MODAL_ID, MODELS_RENAME_MODEL_MODAL_ID, MODELS_VIRTUAL_MODELS_MODAL_ID, VIRTUAL_MODELS_MODAL_ACTION_CREATE_TAB, VIRTUAL_MODELS_MODAL_ACTION_LIST_TAB } from '@features/models/modals/constants.ts';
import { buildConstituentPickerMarkup } from '@features/models/modals/virtualmodelsmodal/constituentpicker/markup.ts';

const buildEditModelModalBody = (): TrustedHtml => {
    const modalId = MODELS_EDIT_MODEL_MODAL_ID;
    return uiHtml`
        <div class="model-edit-panel">
            <div class="form-group u-mb-0 u-p-2">
                <span class="form-label" data-modal-localize="text">${i18n.t('models.modal.edit.actionsLabel')}</span>
                <div class="ui-action-row">
                    <button type="button" class="ui-button ui-variant-neutral model-edit-action" id="${modalUiId(modalId, 'view-model-info')}" data-action="${uiAttr(EDIT_MODEL_MODAL_ACTION_VIEW_INFO)}" aria-label="${uiAttr(i18n.t('models.modal.edit.viewInfo'))}" data-tooltip="${uiAttr(i18n.t('models.modal.edit.viewInfo'))}" data-modal-localize="aria-label data-tooltip">
                        <span data-modal-localize="text">${i18n.t('models.modal.edit.viewInfo')}</span>
                    </button>
                    <button type="button" class="ui-button ui-variant-neutral model-edit-action model-edit-action--rename" id="${modalUiId(modalId, 'rename-model')}" data-action="${uiAttr(EDIT_MODEL_MODAL_ACTION_RENAME)}" aria-label="${uiAttr(i18n.t('models.modal.edit.renameModel'))}" data-tooltip="${uiAttr(i18n.t('models.modal.edit.renameModel'))}" data-modal-localize="aria-label data-tooltip">
                        <span data-modal-localize="text">${i18n.t('models.modal.edit.renameModel')}</span>
                    </button>
                    <button type="button" class="ui-button ui-variant-primary model-edit-action" id="${modalUiId(modalId, 'test-model')}" data-action="${uiAttr(EDIT_MODEL_MODAL_ACTION_TEST_MODEL)}" aria-label="${uiAttr(i18n.t('models.modal.edit.testModel'))}" data-tooltip="${uiAttr(i18n.t('models.modal.edit.testModel'))}" data-modal-localize="aria-label data-tooltip">
                        <span data-modal-localize="text">${i18n.t('models.modal.edit.testModel')}</span>
                    </button>
                    <button type="button" class="ui-button ui-variant-warning model-edit-action model-edit-action--parameters" id="${modalUiId(modalId, 'edit-parameters')}" data-action="${uiAttr(EDIT_MODEL_MODAL_ACTION_EDIT_PARAMETERS)}" aria-label="${uiAttr(i18n.t('models.modal.edit.editParameters'))}" data-tooltip="${uiAttr(i18n.t('models.modal.edit.editParameters'))}" data-modal-localize="aria-label data-tooltip">
                        <span data-modal-localize="text">${i18n.t('models.modal.edit.editParameters')}</span>
                    </button>
                    <button type="button" class="ui-button ui-variant-primary model-edit-action model-edit-action--copy model-edit-source-copy-mobile" id="${modalUiId(modalId, 'copy-source-id-mobile')}" data-action="${uiAttr(EDIT_MODEL_MODAL_ACTION_COPY_SOURCE)}" aria-label="${uiAttr(i18n.t('models.modal.edit.copyName'))}" data-tooltip="${uiAttr(i18n.t('models.modal.edit.copyName'))}" data-modal-localize="aria-label data-tooltip">
                        <span data-modal-localize="text">${i18n.t('models.modal.edit.copyName')}</span>
                    </button>
                    <button type="button" class="ui-button ui-variant-danger model-edit-action model-edit-action--delete" id="${modalUiId(modalId, 'delete-model')}" data-action="${uiAttr(EDIT_MODEL_MODAL_ACTION_DELETE)}" aria-label="${uiAttr(i18n.t('models.modal.edit.deleteModel'))}" data-tooltip="${uiAttr(i18n.t('models.modal.edit.deleteModel'))}" data-modal-localize="aria-label data-tooltip">
                        <span data-modal-localize="text">${i18n.t('models.modal.edit.deleteModel')}</span>
                    </button>
                </div>
            </div>
            <div class="model-edit-field-row">
                <div class="form-group u-mb-0 u-p-2">
                    <span class="form-label" data-modal-localize="text">${i18n.t('models.modal.edit.sourceModelIdLabel')}</span>
                    <div class="model-edit-source-row">
                        <div id="${modalUiId(modalId, 'source-model-id')}" class="form-input form-input--static u-ltr-island model-edit-source-value"></div>
                        <button type="button" class="ui-button ui-variant-primary model-edit-action model-edit-action--copy model-edit-source-copy" id="${modalUiId(modalId, 'copy-source-id')}" data-action="${uiAttr(EDIT_MODEL_MODAL_ACTION_COPY_SOURCE)}" aria-label="${uiAttr(i18n.t('models.modal.edit.copyName'))}" data-tooltip="${uiAttr(i18n.t('models.modal.edit.copyName'))}" data-modal-localize="aria-label data-tooltip">
                            <span data-modal-localize="text">${i18n.t('models.modal.edit.copyName')}</span>
                        </button>
                    </div>
                </div>
                <div class="form-group u-mb-0 setting-change-surface u-border-none" id="${modalUiId(modalId, 'enabled-field')}">
                    <span class="form-label" data-modal-localize="text">${i18n.t('models.modal.edit.availabilityLabel')}</span>
                    <div class="model-edit-enabled-row">
                        <label class="model-edit-enabled-toggle toggle-switch" id="${modalUiId(modalId, 'enabled-toggle')}" data-action="${uiAttr(EDIT_MODEL_MODAL_ACTION_TOGGLE_ENABLED)}">
                            <input type="checkbox" id="${modalUiId(modalId, 'enabled-checkbox')}" aria-label="${uiAttr(i18n.t('common.enabled'))}" data-modal-localize="aria-label">
                            <span class="slider"></span>
                            <span class="toggle-label" data-modal-localize="text">${i18n.t('common.enabled')}</span>
                        </label>
                        <span class="model-edit-enabled-state" id="${modalUiId(modalId, 'enabled-state')}"></span>
                    </div>
                    <div class="form-help" data-modal-localize="text">${i18n.t('models.modal.edit.enabledHelp')}</div>
                </div>
            </div>
            <div class="form-group u-mb-0 u-p-2" id="${modalUiId(modalId, 'capabilities-field')}">
                <span class="form-label" data-modal-localize="text">${i18n.t('models.modal.edit.capabilitiesLabel')}</span>
                <div class="model-edit-capabilities" id="${modalUiId(modalId, 'capabilities')}"></div>
            </div>
        </div>
    `;
};

const buildRenameModelModalBody = (): TrustedHtml => {
    const modalId = MODELS_RENAME_MODEL_MODAL_ID;
    return uiHtml`
        <div class="model-rename-form">
            <div class="form-group setting-change-surface">
                <span class="form-label" data-modal-localize="text">${i18n.t('models.modal.rename.sourceModelIdLabel')}</span>
                <div id="${modalUiId(modalId, 'source-model-id')}" class="form-input form-input--static u-ltr-island"></div>
            </div>
            <div class="form-group setting-change-surface" id="${modalUiId(modalId, 'alias-field')}">
                <label for="${modalUiId(modalId, 'alias-input')}" data-modal-localize="text">${i18n.t('models.modal.rename.aliasLabel')}</label>
                <input type="text" id="${modalUiId(modalId, 'alias-input')}" aria-describedby="${modalUiId(modalId, 'alias-help')}" class="form-input model-rename-input" placeholder="${uiAttr(i18n.t('models.modal.rename.aliasPlaceholder'))}" data-modal-localize="placeholder">
                <div id="${modalUiId(modalId, 'alias-help')}" class="form-help" data-modal-localize="text">${i18n.t('models.modal.rename.aliasHelp')}</div>
            </div>
        </div>
    `;
};

const buildProvidersModalBody = (): TrustedHtml => {
    const modalId = MODELS_PROVIDERS_MODAL_ID;
    return uiHtml`
        <div id="${modalUiId(modalId, 'providers-list')}" class="providers-list"></div>
    `;
};

const buildVirtualModelsTabs = (): TrustedHtml => {
    const modalId = MODELS_VIRTUAL_MODELS_MODAL_ID;
    return uiHtml`
        <div class="tabs-container">
            <div class="tabs-nav-wrapper">
                <nav class="tabs-nav" role="tablist">
                    <button class="tabs-tab is-active" data-tab="vm-create" data-action="${uiAttr(VIRTUAL_MODELS_MODAL_ACTION_CREATE_TAB)}" id="${modalUiId(modalId, 'vm-tab-create')}" type="button" role="tab" aria-selected="true" aria-controls="${modalUiId(modalId, 'vm-form-create')}" aria-label="${uiAttr(i18n.t('models.modal.virtualModels.createTitle'))}" data-tooltip="${uiAttr(i18n.t('models.modal.virtualModels.createTitle'))}" data-modal-localize="aria-label data-tooltip">
                        <span class="tabs-tab-label" data-modal-localize="text">${i18n.t('models.modal.virtualModels.createTitle')}</span>
                    </button>
                    <button class="tabs-tab" data-tab="vm-list" data-action="${uiAttr(VIRTUAL_MODELS_MODAL_ACTION_LIST_TAB)}" id="${modalUiId(modalId, 'vm-tab-list')}" type="button" role="tab" aria-selected="false" aria-controls="${modalUiId(modalId, 'vm-list')}" aria-label="${uiAttr(i18n.t('models.actions.manageVirtualModels'))}" data-tooltip="${uiAttr(i18n.t('models.actions.manageVirtualModels'))}" data-modal-localize="aria-label data-tooltip">
                        <span class="tabs-tab-label" data-modal-localize="text">${i18n.t('models.actions.manageVirtualModels')}</span>
                    </button>
                </nav>
            </div>
        </div>
    `;
};

const buildVirtualModelsBody = (): TrustedHtml => {
    const modalId = MODELS_VIRTUAL_MODELS_MODAL_ID;
    const constituentPicker = buildConstituentPickerMarkup({ modalId, token: 'vm-models' });
    return uiHtml`
        <div id="${modalUiId(modalId, 'vm-form-create')}" class="modal-form-section" role="tabpanel" aria-labelledby="${modalUiId(modalId, 'vm-tab-create')}">
            <div class="form-group setting-change-surface" id="${modalUiId(modalId, 'vm-name-field')}">
                <label for="${modalUiId(modalId, 'vm-name')}" data-modal-localize="text">${i18n.t('models.modal.virtualModels.name')} ${renderRequiredFieldMarker()}</label>
                <input type="text" id="${modalUiId(modalId, 'vm-name')}" class="form-input" placeholder="${uiAttr(i18n.t('models.modal.virtualModels.namePlaceholder'))}" data-modal-localize="placeholder">
            </div>
            <div class="form-group setting-change-surface" id="${modalUiId(modalId, 'vm-strategy-field')}">
                <label for="${modalUiId(modalId, 'vm-strategy')}" data-modal-localize="text">${i18n.t('models.modal.virtualModels.strategy')}</label>
                ${toTrustedUiHtml(
                    renderStandardDropdownSelectControl(`<select id="${modalUiId(modalId, 'vm-strategy')}" class="form-input">
                    <option value="load_balancing" data-modal-localize="text">${uiText(i18n.t('models.strategies.load_balancing')).html}</option>
                    <option value="failover" data-modal-localize="text">${uiText(i18n.t('models.strategies.failover')).html}</option>
                </select>`)
                )}
                <div class="form-help" data-modal-localize="text">${i18n.t('models.modal.virtualModels.strategyHelp')}</div>
            </div>
            <div class="form-group setting-change-surface setting-change-surface--child-selection" id="${modalUiId(modalId, 'vm-models-field')}">
                <label data-modal-localize="text">${i18n.t('models.modal.virtualModels.constituentModels')}</label>
                ${constituentPicker}
            </div>
        </div>
            <div id="${modalUiId(modalId, 'vm-list')}" class="modal-form-section u-hidden" role="tabpanel" aria-labelledby="${modalUiId(modalId, 'vm-tab-list')}" aria-hidden="true" hidden>
                <div id="${modalUiId(modalId, 'virtual-models-list')}" class="providers-list"></div>
            </div>
    `;
};

export { buildEditModelModalBody, buildProvidersModalBody, buildRenameModelModalBody, buildVirtualModelsBody, buildVirtualModelsTabs };
