/* SoAI - Shared file browser address bar markup [frontend/assets/ts/core/fileexplorerbrowser/addressBarMarkup.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import type { FileBrowserAddressBarActions, FileBrowserAddressBarLabels, FileBrowserGetIconSync } from '@core/fileexplorerbrowser/chromeContracts.ts';
import { renderLabelAttributes, type TrustedHtml } from '@core/security/public.ts';
import { EMPTY_UI_HTML, joinUiHtml, staticUiHtml, uiAttr, uiAttributes, uiHtml } from '@core/security/uiHtml.ts';
import type { IconName } from '@core/ui/icons/iconRegistry.generated.ts';
import { renderIconSlot } from '@core/ui/icons/view.ts';

interface FileBrowserAddressBarOptions {
    readonly idPrefix: string;
    readonly actions: FileBrowserAddressBarActions;
    readonly labels: FileBrowserAddressBarLabels;
    readonly searchContainerId: string;
    readonly searchContent: TrustedHtml;
    readonly navigationExtras?: TrustedHtml | undefined;
    readonly getIconSync: FileBrowserGetIconSync;
}

interface FileBrowserToolbarOptions {
    readonly addressField: TrustedHtml;
    readonly searchContent: TrustedHtml;
    readonly searchContainerId?: string;
    readonly navigation?: TrustedHtml;
    readonly label: string;
}

interface FileBrowserNavigationButton {
    id: string;
    action: string;
    icon: IconName;
    label: string;
    disabled?: boolean;
    className?: string;
}

const renderFileBrowserNavigationButton = (button: FileBrowserNavigationButton, getIconSync: FileBrowserGetIconSync): TrustedHtml => {
    const icon = getIconSync(button.icon, { size: 18, strokeWidth: 1.5 });
    const disabledMarkup = button.disabled === true ? staticUiHtml` disabled` : EMPTY_UI_HTML;
    const className = ['ui-icon-button', 'file-explorer-address-bar__navigate', button.className].filter(Boolean).join(' ');
    return uiHtml`<button type="button" id="${uiAttr(button.id)}" class="${uiAttr(className)}" data-action="${uiAttr(button.action)}"${disabledMarkup}${renderLabelAttributes(button.label)}>${renderIconSlot(icon)}</button>`;
};

const renderFileBrowserNavigation = (options: Pick<FileBrowserAddressBarOptions, 'idPrefix' | 'getIconSync'> & { actions: Pick<FileBrowserAddressBarActions, 'navigatePrevious' | 'navigateNext' | 'navigateUp' | 'navigateHome'>; labels: Pick<FileBrowserAddressBarLabels, 'previous' | 'next' | 'up' | 'home'> }): TrustedHtml =>
    joinUiHtml(
        [
            { id: `${options.idPrefix}-navigate-previous`, action: options.actions.navigatePrevious, icon: 'chevron-left', label: options.labels.previous, disabled: true },
            { id: `${options.idPrefix}-navigate-next`, action: options.actions.navigateNext, icon: 'chevron-right', label: options.labels.next, disabled: true },
            { id: `${options.idPrefix}-navigate-up`, action: options.actions.navigateUp, icon: 'chevron-up', label: options.labels.up, disabled: true, className: 'file-explorer-address-bar__navigate--up' },
            { id: `${options.idPrefix}-navigate-home`, action: options.actions.navigateHome, icon: 'home', label: options.labels.home, disabled: true, className: 'file-explorer-address-bar__navigate--home' }
        ].map((button: FileBrowserNavigationButton) => renderFileBrowserNavigationButton(button, options.getIconSync))
    );

const renderAddressField = (options: FileBrowserAddressBarOptions): TrustedHtml => {
    const rootIcon = options.getIconSync('folder', { size: 15, strokeWidth: 1.5 });
    const refreshIcon = options.getIconSync('refresh', { size: 18, strokeWidth: 1.5 });
    const goIcon = options.getIconSync('arrow-right', { size: 18, strokeWidth: 1.5 });
    return uiHtml`<div class="file-explorer-address-bar__field ui-inline-action-field"><span dir="ltr" class="file-explorer-breadcrumb__root-icon" aria-hidden="true">${renderIconSlot(rootIcon)}</span><div dir="ltr" id="${uiAttr(`${options.idPrefix}-current-path`)}" class="file-explorer-breadcrumb" tabindex="-1" role="navigation" aria-label="${uiAttr(options.labels.breadcrumb)}" data-current-path="/"></div><input dir="ltr" type="text" id="${uiAttr(`${options.idPrefix}-current-path-input`)}" class="ui-inline-text-edit__input file-explorer-address-bar__input u-hidden" aria-label="${uiAttr(options.labels.editPath)}"><button type="button" id="${uiAttr(`${options.idPrefix}-refresh`)}" class="ui-inline-action-field__button file-explorer-address-bar__refresh" data-action="${uiAttr(options.actions.refresh)}"${renderLabelAttributes(options.labels.refresh)}><span class="ui-inline-action-field__icon" aria-hidden="true">${refreshIcon}</span></button><button type="button" class="ui-inline-action-field__button ui-inline-text-edit__save file-explorer-address-bar__save u-hidden" data-action="${uiAttr(options.actions.pathEditSave)}"${renderLabelAttributes(options.labels.go)}><span class="ui-inline-action-field__icon" aria-hidden="true">${goIcon}</span></button></div>`;
};

const renderFileBrowserToolbar = (options: FileBrowserToolbarOptions): TrustedHtml => uiHtml`<div class="file-explorer-address-bar" role="toolbar" aria-label="${uiAttr(options.label)}" data-modal-localize="aria-label">${options.navigation ?? EMPTY_UI_HTML}${options.addressField}<div${uiAttributes({ id: options.searchContainerId })} class="file-explorer-address-bar__search" role="search">${options.searchContent}</div></div>`;

const renderFileBrowserAddressBar = (options: FileBrowserAddressBarOptions): TrustedHtml =>
    renderFileBrowserToolbar({
        addressField: renderAddressField(options),
        navigation: joinUiHtml([renderFileBrowserNavigation(options), options.navigationExtras ?? EMPTY_UI_HTML]),
        searchContent: options.searchContent,
        searchContainerId: options.searchContainerId,
        label: options.labels.addressBar
    });

export { renderFileBrowserAddressBar, renderFileBrowserNavigation, renderFileBrowserNavigationButton, renderFileBrowserToolbar };
export type { FileBrowserAddressBarOptions };
