/* SoAI - Preset library tab markup [frontend/assets/ts/core/presets/library/markup.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { i18n } from '@core/i18n/index.ts';
import { modalUiId } from '@core/modals/uiIds.ts';
import type { TrustedHtml } from '@core/security/public.ts';
import { EMPTY_UI_HTML, uiAttr, uiHtml } from '@core/security/uiHtml.ts';

type PresetLibraryTabMarkupOptions = Readonly<{
    modalId: string;
    newPresetAction: string;
    contentClassName: string;
    utility?: TrustedHtml | undefined;
}>;

const renderPresetLibraryTab = (options: PresetLibraryTabMarkupOptions): TrustedHtml => {
    const id = (token: string): string => modalUiId(options.modalId, token);
    const newLabel = i18n.t('presets.library.newAction');
    return uiHtml`<div id="${uiAttr(id('presets-content'))}" class="${uiAttr(`tab-content ${options.contentClassName}`)}">
  <div class="configuration-library preset-library" data-preset-library-state="loading" data-library-loading="true">
    <div id="${uiAttr(id('preset-toolbar'))}" class="configuration-library-toolbar preset-library-toolbar">
      <div class="searchbar-container searchbar-container--collection preset-library-search-surface">
        <input id="${uiAttr(id('preset-search'))}" class="searchbar-input" type="search" autocomplete="off" spellcheck="false" aria-label="${uiAttr(i18n.t('presets.library.searchLabel'))}" placeholder="${uiAttr(i18n.t('presets.library.searchPlaceholder'))}" data-modal-localize="placeholder aria-label">
      </div>
      <div class="configuration-actions">
        <button type="button" class="ui-button ui-variant-accent preset-library-new-action" data-action="${uiAttr(options.newPresetAction)}" aria-label="${uiAttr(newLabel)}" data-tooltip="${uiAttr(newLabel)}" data-modal-localize="aria-label data-tooltip"><span data-modal-localize="text">${newLabel}</span></button>
      </div>
    </div>
    <div id="${uiAttr(id('preset-editor'))}" class="preset-library-editor glass-surface-full u-hidden"></div>
    <div id="${uiAttr(id('preset-list'))}" class="ui-collection-grid ui-modal-grid configuration-library-list preset-library-list" role="list" aria-label="${uiAttr(i18n.t('presets.library.listLabel'))}" data-modal-localize="aria-label"></div>
    <div id="${uiAttr(id('preset-empty'))}" class="u-hidden"></div>
    <div id="${uiAttr(id('preset-status'))}" class="ui-collection-notice glass-surface-medium u-hidden" role="status" aria-live="polite"></div>${options.utility ?? EMPTY_UI_HTML}
  </div>
</div>`;
};

export { renderPresetLibraryTab };
