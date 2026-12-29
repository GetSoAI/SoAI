/* SoAI - Studio configuration controls and staged values [frontend/assets/ts/pages/studio/modals/configurationFormDomain.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { isStudioImageBackdrop } from '@core/api/contracts/studioPresetContracts.ts';
import { setPresenceHidden } from '@core/animations/presence/public.ts';
import { dom } from '@core/dom/dom.ts';
import { readFormControlValue, type NamedFormField } from '@core/dom/formFields.ts';
import { i18n } from '@core/i18n/index.ts';
import { modalUiId } from '@core/modals/uiIds.ts';
import { DEFAULT_STUDIO_OUTPUT_QUALITY, isStudioDeliveryFormat, isStudioDeliveryQuality } from '@core/studio/deliveryEncoding.ts';
import { updateToggleLabel } from '@core/toggleSwitch.ts';
import type { JsonValue } from '@core/types/jsonValues.ts';
import { setControlDisabledState, setControlDisabledStateForEach } from '@core/ui/controls/disabledState.ts';
import type { StudioPreferences } from '@pages/studio/contracts/sessionDomain.ts';
import { STUDIO_CONFIGURATION_FIELDS, STUDIO_CONFIGURATION_MODAL } from '@pages/studio/modals/configurationModal.ts';

const requireField = <T extends HTMLElement>(modal: HTMLElement, token: string, type: { new (): T; prototype: T }): T => {
    const element = dom.resolve(`#${modalUiId(STUDIO_CONFIGURATION_MODAL, token)}`, modal);
    if (!(element instanceof type)) throw new TypeError(`Studio configuration requires ${token}`);
    return element;
};

const createStudioConfigurationForm = (modal: HTMLElement) => {
    const fields = STUDIO_CONFIGURATION_FIELDS;
    const enterGenerates = requireField(modal, fields.enterGenerates, HTMLInputElement);
    const rememberMode = requireField(modal, fields.rememberMode, HTMLInputElement);
    const imageBackdrop = requireField(modal, fields.imageBackdrop, HTMLSelectElement);
    const showUpscaleOriginals = requireField(modal, fields.showUpscaleOriginals, HTMLInputElement);
    const showClearButton = requireField(modal, fields.showClearButton, HTMLInputElement);
    const format = requireField(modal, fields.outputFormat, HTMLSelectElement);
    const quality = requireField(modal, fields.outputQuality, HTMLInputElement);
    const qualityValue = requireField(modal, fields.outputQualityValue, HTMLElement);
    const qualityRow = requireField(modal, fields.outputQualityRow, HTMLElement);
    const qualityLabel = requireField(modal, fields.outputQualityLabel, HTMLElement);
    const qualityHint = requireField(modal, fields.outputQualityHint, HTMLElement);
    const enabledHint = requireField(modal, fields.enterGeneratesEnabledHint, HTMLElement);
    const disabledHint = requireField(modal, fields.enterGeneratesDisabledHint, HTMLElement);
    const toggles = [enterGenerates, rememberMode, showUpscaleOriginals, showClearButton];
    const sync = (locked: boolean): void => {
        for (const input of toggles) updateToggleLabel(input, { checked: input.checked });
        enabledHint.hidden = !enterGenerates.checked;
        disabledHint.hidden = enterGenerates.checked;
        const hidden = format.value === 'default';
        setPresenceHidden(qualityRow, hidden, { animate: false });
        setControlDisabledState(quality, hidden || locked);
        setControlDisabledStateForEach([...toggles, imageBackdrop, format], locked);
        qualityLabel.textContent = format.value === 'png' ? i18n.t('studio.configuration.pngCompression') : i18n.t('studio.configuration.outputQuality');
        qualityHint.textContent = format.value === 'png' ? i18n.t('studio.configuration.pngCompressionHint') : i18n.t('studio.configuration.outputQualityHint');
        const value = i18n.formatNumber(quality.valueAsNumber);
        qualityValue.textContent = value;
        quality.setAttribute('aria-valuetext', value);
    };
    return {
        sync,
        trackedValue: (control: NamedFormField): JsonValue => (control === quality && format.value === 'default' ? null : readFormControlValue(control)),
        write(preferences: StudioPreferences): void {
            imageBackdrop.value = preferences.imageBackdrop;
            enterGenerates.checked = preferences.enterGenerates;
            rememberMode.checked = preferences.rememberMode;
            showUpscaleOriginals.checked = preferences.showUpscaleOriginals;
            showClearButton.checked = preferences.showClearButton;
            format.value = preferences.outputEncoding.format;
            quality.value = String('quality' in preferences.outputEncoding ? preferences.outputEncoding.quality : DEFAULT_STUDIO_OUTPUT_QUALITY);
        },
        read(): StudioPreferences {
            const backdrop = imageBackdrop.value;
            const selectedFormat = format.value;
            const selectedQuality = quality.valueAsNumber;
            if (!isStudioImageBackdrop(backdrop) || !isStudioDeliveryFormat(selectedFormat) || !isStudioDeliveryQuality(selectedQuality)) throw new TypeError('Studio configuration control value is invalid.');
            return {
                imageBackdrop: backdrop,
                showUpscaleOriginals: showUpscaleOriginals.checked,
                enterGenerates: enterGenerates.checked,
                rememberMode: rememberMode.checked,
                showClearButton: showClearButton.checked,
                outputEncoding: selectedFormat === 'default' ? { format: selectedFormat } : { format: selectedFormat, quality: selectedQuality }
            };
        }
    };
};

export { createStudioConfigurationForm, requireField };
