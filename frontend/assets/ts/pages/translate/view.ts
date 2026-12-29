/* SoAI - Translate workspace view [frontend/assets/ts/pages/translate/view.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { renderDropdownSelectControl } from '@core/ui/dropdown/selectControl.ts';
import { renderFlagSelectControl } from '@core/ui/dropdown/flagSelect.ts';
import { i18n } from '@core/i18n/index.ts';
import type { GenerateStandardHeaderOptions } from '@core/routing/pages/pagetypes/public.ts';
import { renderLabelAttributes, toTrustedUiHtml, type TrustedHtml } from '@core/security/public.ts';
import { EMPTY_UI_HTML, uiHtml, uiAttr, uiAttributes } from '@core/security/uiHtml.ts';
import { renderIconSlot } from '@core/ui/icons/view.ts';

const renderSelect = (action: 'model' | 'source' | 'target', label: string, prefix?: TrustedHtml): TrustedHtml => {
    const search = action === 'model' ? EMPTY_UI_HTML : uiAttributes({ 'data-picker-search': i18n.t('translation.page.searchLanguages') });
    const select = uiHtml`<select${search} class="${action === 'model' ? 'form-input' : 'form-select'}" data-action="${uiAttr(action)}" aria-label="${uiAttr(label)}" data-tooltip="${uiAttr(label)}" disabled></select>`;
    const shellAttributes = { 'data-presence-suspended': '' };
    return toTrustedUiHtml(action === 'model' ? renderDropdownSelectControl({ selectMarkup: select.html, shellAttributes }) : renderFlagSelectControl(uiHtml`${prefix ?? EMPTY_UI_HTML}${select}`.html, shellAttributes));
};

const renderTranslate = (generateHeader: (options: GenerateStandardHeaderOptions) => TrustedHtml, icons: { swap: TrustedHtml; detect: TrustedHtml }): TrustedHtml => {
    const translateLabel = i18n.t('nav.translate');
    const stopLabel = i18n.t('translation.page.stop');
    const copyDraftLabel = i18n.t('translation.page.copyDraft');
    const reloadLabel = i18n.t('translation.page.reload');
    const clearLabel = i18n.t('translation.page.clearLabel');
    const copyLabel = i18n.t('common.copy');
    const swapLabel = i18n.t('translation.page.swap');
    const header = generateHeader({
        containerClass: 'translate-workspace page-scrollable',
        contentAreaClass: 'page-content-area translate-content',
        title: translateLabel,
        description: i18n.t('translation.page.description'),
        floating: true
    });
    const content = uiHtml`
        <div class="translate-toolbar" data-pane-glide-group>
            <div class="translate-model-field">
                <h2 class="section-title">${i18n.t('translation.page.model')}</h2>
                ${renderSelect('model', i18n.t('translation.page.model'))}
            </div>
            <button class="ui-button ui-variant-neutral" type="button" data-action="copyDraft" data-pane-glide-control data-presence hidden ${renderLabelAttributes(copyDraftLabel)}>${copyDraftLabel}</button>
            <button class="ui-button ui-variant-neutral" type="button" data-action="reload" data-pane-glide-control data-presence hidden ${renderLabelAttributes(reloadLabel)}>${reloadLabel}</button>
        </div>
        <div class="translate-panes" data-pane-glide-group>
            <div class="ui-surface-panel translate-pane" data-translate-source-pane>
                ${renderSelect('source', i18n.t('translation.page.source'), renderIconSlot(icons.detect, { className: 'dropdown-select__prefix-icon' }))}
                <button class="ui-button ui-variant-neutral" type="button" data-action="clear" data-pane-glide-control data-presence hidden disabled ${renderLabelAttributes({ ariaLabel: clearLabel, tooltip: i18n.t('translation.page.clear') })}>${clearLabel}</button>
                <div class="translate-task-actions" data-presence-morph>
                    <button class="ui-button ui-variant-success" type="button" data-action="submit" data-pane-glide-control data-presence aria-keyshortcuts="Control+Enter Meta+Enter" disabled ${renderLabelAttributes(translateLabel)}>${translateLabel}</button>
                    <button class="ui-button ui-variant-danger" type="button" data-action="stop" data-pane-glide-control data-presence hidden ${renderLabelAttributes(stopLabel)}>${stopLabel}</button>
                </div>
                <textarea class="form-input" data-action="text" aria-label="${uiAttr(i18n.t('translation.page.sourceText'))}" dir="auto" rows="7" readonly></textarea>
                <span class="translate-source-count" data-pane-glide-control dir="ltr" data-tooltip="${uiAttr(i18n.t('translation.page.sourceCount'))}"></span>
            </div>
            <button class="ui-button ui-variant-neutral" type="button" data-action="swap" data-pane-glide-control data-presence disabled ${renderLabelAttributes(swapLabel)}>${renderIconSlot(icons.swap)}<span data-button-text>${swapLabel}</span></button>
            <div class="ui-surface-panel translate-pane">
                ${renderSelect('target', i18n.t('translation.page.target'))}
                <button class="ui-button ui-variant-primary" type="button" data-action="copy" data-pane-glide-control data-presence disabled ${renderLabelAttributes({ ariaLabel: copyLabel, tooltip: i18n.t('translation.page.copy') })}>${copyLabel}</button>
                <textarea class="form-input translate-output" aria-label="${uiAttr(i18n.t('translation.page.result'))}" dir="auto" rows="7" readonly></textarea>
                <span class="loading-spinner translate-output-spinner" aria-hidden="true" data-presence data-presence-visual-only hidden></span>
            </div>
        </div>
        <span class="visually-hidden" role="status" data-translate-status></span>
    `;
    return toTrustedUiHtml(header.html.replace('<!-- Page content goes here -->', content.html));
};

export { renderTranslate };
