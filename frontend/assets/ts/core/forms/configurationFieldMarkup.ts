/* SoAI - Configuration modal field and toggle markup [frontend/assets/ts/core/forms/configurationFieldMarkup.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { modalUiId } from '@core/modals/uiIds.ts';
import { toTrustedUiHtml, type TrustedHtml } from '@core/security/public.ts';
import { EMPTY_UI_HTML, uiAttr, uiAttributes, uiHtml, type UiAttributeValue } from '@core/security/uiHtml.ts';
import { isString } from '@core/typeGuards.ts';
import { renderToggleSwitch } from '@core/toggleSwitch.ts';

type ConfigurationToggleLabels = Readonly<{ trueLabel: string; falseLabel: string }>;

type ConfigurationToggleOptions = Readonly<{
    modalId: string;
    token: string;
    checked: boolean;
    labels: ConfigurationToggleLabels;
    inputClassName: string;
    inline?: boolean | undefined;
    disabled?: boolean | undefined;
    dataParameter?: string | undefined;
    dataSetting?: string | undefined;
}>;

type ConfigurationFieldOptions = Readonly<{
    label: string | TrustedHtml;
    hint?: string | TrustedHtml | undefined;
    className?: string | undefined;
    attributes?: Readonly<Record<string, UiAttributeValue>> | undefined;
    control: TrustedHtml;
    span?: boolean | undefined;
}>;

type ConfigurationFieldIdentity = { modalId: string; token: string } | { controlId: string };
type ConfigurationToggleFieldOptions = Omit<ConfigurationFieldOptions, 'control'> & ConfigurationToggleOptions;

const renderConfigurationToggle = (options: ConfigurationToggleOptions): string => {
    const dataset: Record<string, string> = {};
    if (options.dataParameter) dataset['param'] = options.dataParameter;
    if (options.dataSetting) dataset['setting'] = options.dataSetting;
    return renderToggleSwitch({
        id: modalUiId(options.modalId, options.token),
        checked: options.checked,
        labels: options.labels,
        inline: options.inline,
        disabled: options.disabled,
        inputClassName: options.inputClassName,
        inputDataset: Object.keys(dataset).length ? dataset : undefined,
        wrapperTag: 'div'
    });
};

const renderConfigurationField = (options: ConfigurationFieldOptions & ConfigurationFieldIdentity): TrustedHtml => uiHtml`<div class="${uiAttr(`form-group setting-change-surface${options.span ? ' configuration-span-full' : ''}${options.className ? ` ${options.className}` : ''}`)}"${uiAttributes(options.attributes ?? {})}>
    <label for="${uiAttr('controlId' in options ? options.controlId : modalUiId(options.modalId, options.token))}" data-modal-localize="text">${options.label}</label>
    ${options.control}
    ${options.hint ? uiHtml`<span${uiAttributes({ class: 'configuration-hint', 'data-modal-localize': isString(options.hint) ? 'text' : undefined })}>${options.hint}</span>` : EMPTY_UI_HTML}
</div>`;

const renderConfigurationRangeInput = (options: { id: string; minimum: number; maximum: number; step: number; value: number; className?: string; attributes?: Readonly<Record<string, UiAttributeValue>> }): TrustedHtml => uiHtml`<input type="range" id="${uiAttr(options.id)}" class="${uiAttr(options.className ? `${options.className} ui-range` : 'ui-range')}" min="${String(options.minimum)}" max="${String(options.maximum)}" step="${String(options.step)}" value="${String(options.value)}"${uiAttributes(options.attributes ?? {})}>`;

const renderConfigurationToggleField = (options: ConfigurationToggleFieldOptions): TrustedHtml => renderConfigurationField({ ...options, control: toTrustedUiHtml(renderConfigurationToggle(options)) });

export { renderConfigurationField, renderConfigurationRangeInput, renderConfigurationToggle, renderConfigurationToggleField };
export type { ConfigurationToggleLabels, ConfigurationToggleOptions };
