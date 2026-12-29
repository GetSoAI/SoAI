/* SoAI - Settings page control layer theme manager controller [frontend/assets/ts/pages/settings/controllers/thememanager/controller.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { setTooltipText } from '@core/ui/tooltips/tooltipAttributes.ts';
import { setPresenceHidden } from '@core/animations/presence/public.ts';
import { canAccessUiSurface, createAccessContextFromAuth, createAccessRequirement } from '@core/access/accessPolicy.ts';
import { getAuthManager } from '@core/auth/public.ts';
import { requireTrimmedDataAttribute } from '@core/dom/attributes.ts';
import { dom } from '@core/dom/dom.ts';
import { narrowButton } from '@core/dom/narrowElement.ts';
import { i18n } from '@core/i18n/index.ts';
import { getSidebarNavigationBlueprint } from '@core/routeregistry/service.ts';
import { securityApi, toTrustedUiHtml } from '@core/security/public.ts';
import { renderControlDisabledAttributes } from '@core/ui/controls/disabledState.ts';
import { UI_IDS } from '@features/settings/public.ts';
import type { AddThemeManagerCleanup, ThemeManagerHost } from '@pages/settings/controllers/thememanager/contracts.ts';

const SIDEBAR_PAGE_ATTRIBUTE = 'page-id';
const LOCKED_SIDEBAR_PAGE_ID = 'dashboard';

interface ThemeCustomizationControllerDependencies {
    host: ThemeManagerHost;
    addCleanup: AddThemeManagerCleanup;
    getGrantedActions: () => ReadonlySet<string>;
}

class ThemeCustomizationController {
    readonly #host: ThemeManagerHost;
    readonly #addCleanup: AddThemeManagerCleanup;
    readonly #getGrantedActions: () => ReadonlySet<string>;

    constructor({ host, addCleanup, getGrantedActions }: ThemeCustomizationControllerDependencies) {
        this.#host = host;
        this.#addCleanup = addCleanup;
        this.#getGrantedActions = getGrantedActions;
    }

    setupSidebarCustomization(): void {
        const button = narrowButton(this.#host.pageDom.requireHTMLElement(UI_IDS.SIDEBAR_EDIT_BTN), `Customization button "${UI_IDS.SIDEBAR_EDIT_BTN}"`);
        const container = this.#host.pageDom.requireHTMLElement(UI_IDS.SIDEBAR_CHECKBOXES_CONTAINER);
        this.#addCleanup(
            this.#host.pageResources.on(button, 'click', () => {
                const opening = button.getAttribute('aria-expanded') !== 'true';
                if (opening) this.#renderSidebarPages(container);
                else this.#saveSidebarPages(container);
                const label = opening ? i18n.t('settings.sidebar.customization.save') : i18n.t('settings.sidebar.customization.edit');
                button.setAttribute('aria-expanded', String(opening));
                button.setAttribute('aria-label', label);
                setTooltipText(button, label);
                button.classList.toggle('ui-variant-warning', !opening);
                button.classList.toggle('ui-variant-accent', opening);
                this.#host.pageDom.updateText(button, label);
                setPresenceHidden(container, !opening);
            })
        );
    }

    #renderSidebarPages(container: HTMLElement): void {
        const hiddenPages = this.#host.storage.getHiddenSidebarPages();
        const accessContext = createAccessContextFromAuth(getAuthManager(), { grantedActions: this.#getGrantedActions() });
        const rows = getSidebarNavigationBlueprint()
            .filter((entry) => canAccessUiSurface(createAccessRequirement({ authenticated: true, admin: entry.adminOnly, actions: entry.actions }), accessContext))
            .map((entry) => {
                if (!entry.getLabel) {
                    throw new Error(`Sidebar item "${entry.id}" is missing getLabel`);
                }
                const checked = hiddenPages.includes(entry.id) ? '' : ' checked';
                const disabled = renderControlDisabledAttributes(entry.id === LOCKED_SIDEBAR_PAGE_ID);
                return `<div class="sidebar-page-item"><label class="toggle-switch"><input type="checkbox" data-${SIDEBAR_PAGE_ATTRIBUTE}="${securityApi.escapeAttribute(entry.id)}"${checked}${disabled}><span class="slider"></span><span class="toggle-label">${securityApi.escapeHtml(entry.getLabel())}</span></label></div>`;
            });
        this.#host.pageDom.updateHtml(container, toTrustedUiHtml(rows.join('')));
    }

    #saveSidebarPages(container: HTMLElement): void {
        const storage = this.#host.storage;
        const checkboxes = dom.resolveAll(`input[type="checkbox"][data-${SIDEBAR_PAGE_ATTRIBUTE}]`, container).filter((element): element is HTMLInputElement => element instanceof HTMLInputElement);
        const editedIds = new Set(checkboxes.map((checkbox) => requireTrimmedDataAttribute(checkbox, SIDEBAR_PAGE_ATTRIBUTE, 'Customization checkbox')));
        const hiddenIds = [...storage.getHiddenSidebarPages().filter((id) => !editedIds.has(id)), ...checkboxes.filter((checkbox) => !checkbox.checked && !checkbox.disabled).map((checkbox) => requireTrimmedDataAttribute(checkbox, SIDEBAR_PAGE_ATTRIBUTE, 'Customization checkbox'))];
        storage.setHiddenSidebarPages(hiddenIds);
    }
}

export { ThemeCustomizationController };
