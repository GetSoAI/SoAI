/* SoAI - Studio configuration dialog definition [frontend/assets/ts/pages/studio/modals/configurationModal.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { DEFAULT_STUDIO_OUTPUT_QUALITY, STUDIO_DELIVERY_FORMATS } from '@core/studio/deliveryEncoding.ts';
import { STUDIO_IMAGE_BACKDROPS, type StudioImageBackdrop } from '@core/api/contracts/studioPresetContracts.ts';
import { renderConfigurationField, renderConfigurationRangeInput, renderConfigurationToggleField, type ConfigurationToggleLabels } from '@core/forms/configurationFieldMarkup.ts';
import { i18n } from '@core/i18n/index.ts';
import { renderModalFooterActionButton, renderModalFooterCloseButton } from '@core/modals/footerButtons.ts';
import { MODAL_HEADER_CLOSE_SELECTOR } from '@core/modals/headerButtons.ts';
import type { ModalDefinition } from '@core/modals/modalPresenter.ts';
import { renderModalBody, renderModalLoadingState, renderSplitModalFooter, renderStandardModalHeader } from '@core/modals/scaffold.ts';
import { createModalElement } from '@core/modals/scaffoldDom.ts';
import { modalUiId } from '@core/modals/uiIds.ts';
import { renderPresetLibraryTab } from '@core/presets/library/markup.ts';
import { toTrustedUiHtml, type TrustedHtml } from '@core/security/public.ts';
import { joinUiHtml, uiAttr, uiHtml } from '@core/security/uiHtml.ts';
import { renderStandardDropdownSelectControl } from '@core/ui/dropdown/selectControl.ts';
import { STUDIO_ACTIONS } from '@pages/studio/actions.ts';

const STUDIO_CONFIGURATION_MODAL = 'studio-configuration-modal';

type StudioConfigurationTab = 'general' | 'display' | 'presets';

const STUDIO_CONFIGURATION_TABS: readonly StudioConfigurationTab[] = ['general', 'display', 'presets'];

const STUDIO_CONFIGURATION_FIELDS = Object.freeze({
    enterGenerates: 'enter-generates',
    enterGeneratesEnabledHint: 'enter-generates-enabled-hint',
    enterGeneratesDisabledHint: 'enter-generates-disabled-hint',
    rememberMode: 'remember-mode',
    showClearButton: 'show-clear-button',
    outputFormat: 'output-format',
    outputQuality: 'output-quality',
    outputQualityValue: 'output-quality-value',
    outputQualityLabel: 'output-quality-label',
    outputQualityHint: 'output-quality-hint',
    outputQualityRow: 'output-quality-row',
    notifications: 'job-notifications',
    imageBackdrop: 'image-backdrop',
    showUpscaleOriginals: 'show-upscale-originals'
});

const isStudioConfigurationTab = (value: string): value is StudioConfigurationTab => STUDIO_CONFIGURATION_TABS.some((tab) => tab === value);

const studioConfigurationTabLabel = (tab: StudioConfigurationTab): string => (tab === 'general' ? i18n.t('studio.configuration.tabs.general') : tab === 'display' ? i18n.t('studio.configuration.tabs.display') : i18n.t('studio.configuration.tabs.presets'));

const backdropLabel = (backdrop: StudioImageBackdrop): string => (backdrop === 'solid' ? i18n.t('studio.configuration.imageBackdropOptions.solid') : backdrop === 'checkerboard' ? i18n.t('studio.configuration.imageBackdropOptions.checkerboard') : i18n.t('studio.configuration.imageBackdropOptions.blurred'));

const toggleLabels = (): ConfigurationToggleLabels => ({ trueLabel: i18n.t('common.enabled'), falseLabel: i18n.t('common.disabled') });

const renderToggle = (token: string, label: string, hint: string | TrustedHtml, disabled = false): TrustedHtml => renderConfigurationToggleField({ modalId: STUDIO_CONFIGURATION_MODAL, token, label, hint, checked: false, disabled, labels: toggleLabels(), inputClassName: `studio-configuration-${token}` });

const renderBackdropSelect = (): TrustedHtml => {
    const options = joinUiHtml(STUDIO_IMAGE_BACKDROPS.map((backdrop) => uiHtml`<option value="${uiAttr(backdrop)}" data-modal-localize="text">${backdropLabel(backdrop)}</option>`));
    const select = uiHtml`<select id="${uiAttr(modalUiId(STUDIO_CONFIGURATION_MODAL, STUDIO_CONFIGURATION_FIELDS.imageBackdrop))}" class="form-input">${options}</select>`;
    return renderConfigurationField({ modalId: STUDIO_CONFIGURATION_MODAL, token: STUDIO_CONFIGURATION_FIELDS.imageBackdrop, label: i18n.t('studio.configuration.imageBackdrop'), hint: i18n.t('studio.configuration.imageBackdropHint'), control: toTrustedUiHtml(renderStandardDropdownSelectControl(select.html)) });
};

const renderOutputFields = (): TrustedHtml => {
    const fields = STUDIO_CONFIGURATION_FIELDS;
    const formatId = modalUiId(STUDIO_CONFIGURATION_MODAL, fields.outputFormat);
    const qualityId = modalUiId(STUDIO_CONFIGURATION_MODAL, fields.outputQuality);
    const options = joinUiHtml(STUDIO_DELIVERY_FORMATS.map((format) => uiHtml`<option value="${format}" data-modal-localize="text">${format === 'default' ? i18n.t('studio.configuration.outputDefault') : format.toUpperCase()}</option>`));
    const select = uiHtml`<select id="${formatId}" class="form-input">${options}</select>`;
    return joinUiHtml([
        renderConfigurationField({ controlId: formatId, label: i18n.t('studio.configuration.outputFormat'), hint: i18n.t('studio.configuration.outputFormatHint'), control: toTrustedUiHtml(renderStandardDropdownSelectControl(select.html)) }),
        renderConfigurationField({
            controlId: qualityId,
            label: uiHtml`<span id="${modalUiId(STUDIO_CONFIGURATION_MODAL, fields.outputQualityLabel)}">${i18n.t('studio.configuration.outputQuality')}</span>: <span id="${modalUiId(STUDIO_CONFIGURATION_MODAL, fields.outputQualityValue)}">${i18n.formatNumber(DEFAULT_STUDIO_OUTPUT_QUALITY)}</span>`,
            hint: uiHtml`<span id="${modalUiId(STUDIO_CONFIGURATION_MODAL, fields.outputQualityHint)}">${i18n.t('studio.configuration.outputQualityHint')}</span>`,
            attributes: { id: modalUiId(STUDIO_CONFIGURATION_MODAL, fields.outputQualityRow), hidden: true, 'data-modal-localization-owner': 'session' },
            control: uiHtml`<div class="configuration-range-control">${renderConfigurationRangeInput({ id: qualityId, minimum: 1, maximum: 10, step: 1, value: DEFAULT_STUDIO_OUTPUT_QUALITY, attributes: { 'aria-labelledby': modalUiId(STUDIO_CONFIGURATION_MODAL, fields.outputQualityLabel), 'aria-describedby': modalUiId(STUDIO_CONFIGURATION_MODAL, fields.outputQualityHint) } })}</div>`
        })
    ]);
};

const renderPanel = (tab: Exclude<StudioConfigurationTab, 'presets'>, fields: TrustedHtml): TrustedHtml =>
    uiHtml`<div id="${uiAttr(modalUiId(STUDIO_CONFIGURATION_MODAL, `${tab}-content`))}" class="tab-content">
    <div id="${uiAttr(modalUiId(STUDIO_CONFIGURATION_MODAL, `${tab}-notice`))}" class="ui-collection-notice glass-surface-medium u-hidden" role="status" aria-live="polite"></div>
    <div id="${uiAttr(modalUiId(STUDIO_CONFIGURATION_MODAL, `${tab}-fields`))}" class="configuration-grid ui-modal-grid">${fields}</div>
</div>`;

const renderStudioConfigurationBody = (): TrustedHtml => {
    const enterHint = uiHtml`<span id="${uiAttr(modalUiId(STUDIO_CONFIGURATION_MODAL, STUDIO_CONFIGURATION_FIELDS.enterGeneratesEnabledHint))}" data-modal-localize="text" hidden>${i18n.t('studio.configuration.enterGeneratesHint')}</span><span id="${uiAttr(modalUiId(STUDIO_CONFIGURATION_MODAL, STUDIO_CONFIGURATION_FIELDS.enterGeneratesDisabledHint))}" data-modal-localize="text">${i18n.t('studio.configuration.enterGeneratesDisabledHint')}</span>`;
    const notifications = renderToggle(STUDIO_CONFIGURATION_FIELDS.notifications, i18n.t('studio.configuration.notifications'), i18n.t('studio.configuration.notificationsHint'), true);
    const general = renderPanel('general', joinUiHtml([renderToggle(STUDIO_CONFIGURATION_FIELDS.enterGenerates, i18n.t('studio.configuration.enterGenerates'), enterHint), renderToggle(STUDIO_CONFIGURATION_FIELDS.rememberMode, i18n.t('studio.configuration.rememberMode'), i18n.t('studio.configuration.rememberModeHint')), renderToggle(STUDIO_CONFIGURATION_FIELDS.showClearButton, i18n.t('studio.configuration.showClearButton'), i18n.t('studio.configuration.showClearButtonHint')), notifications, renderOutputFields()]));
    const display = renderPanel('display', joinUiHtml([renderBackdropSelect(), renderToggle(STUDIO_CONFIGURATION_FIELDS.showUpscaleOriginals, i18n.t('studio.configuration.showUpscaleOriginals'), i18n.t('studio.configuration.showUpscaleOriginalsHint'))]));
    const warningId = modalUiId(STUDIO_CONFIGURATION_MODAL, 'preset-warning');
    const presets = renderPresetLibraryTab({ modalId: STUDIO_CONFIGURATION_MODAL, newPresetAction: STUDIO_ACTIONS.newPreset, contentClassName: 'studio-configuration-presets-content', utility: uiHtml`<p id="${uiAttr(warningId)}" class="form-disclaimer form-disclaimer-warning studio-inline-notice" role="status" data-presence data-presence-atomic hidden></p>` });
    return uiHtml`<div class="configuration-modal-scroll">${general}${display}${presets}</div>${renderModalLoadingState({ text: i18n.t('common.loading'), overlay: true, className: 'configuration-modal-loading' })}`;
};

const studioConfigurationDefinition: ModalDefinition = {
    id: STUDIO_CONFIGURATION_MODAL,
    layout: 'lg',
    initialFocusSelector: MODAL_HEADER_CLOSE_SELECTOR,
    createElement: () => {
        const closeLabel = i18n.t('common.close');
        return createModalElement({
            id: STUDIO_CONFIGURATION_MODAL,
            contentClassName: 'configuration-modal',
            rootAttributes: { 'data-page-scope': 'studio' },
            header: renderStandardModalHeader({
                modalId: STUDIO_CONFIGURATION_MODAL,
                title: i18n.t('studio.configuration.title'),
                description: i18n.t('common.modalDescriptions.studioConfiguration'),
                closeLabel,
                sections: uiHtml`<div id="${uiAttr(modalUiId(STUDIO_CONFIGURATION_MODAL, 'tabs'))}"></div>`
            }),
            body: renderModalBody(renderStudioConfigurationBody()),
            footer: renderSplitModalFooter({
                left: renderModalFooterCloseButton({ modalId: STUDIO_CONFIGURATION_MODAL, text: closeLabel }),
                right: renderModalFooterActionButton({ id: modalUiId(STUDIO_CONFIGURATION_MODAL, 'save'), text: i18n.t('common.save'), variant: 'accent', action: STUDIO_ACTIONS.saveConfiguration, disabled: true })
            })
        });
    }
};

export { isStudioConfigurationTab, STUDIO_CONFIGURATION_FIELDS, STUDIO_CONFIGURATION_MODAL, STUDIO_CONFIGURATION_TABS, studioConfigurationDefinition, studioConfigurationTabLabel };
export type { StudioConfigurationTab };
