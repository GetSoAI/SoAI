/* SoAI - Settings theme option carousel [frontend/assets/ts/pages/settings/controllers/thememanager/themeOptionCarouselWidget.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { requireClosestElement } from '@core/dom/attributes.ts';
import { dom } from '@core/dom/dom.ts';
import { inlineDelta, scrollByInline } from '@core/layout/direction.ts';
import { measureLayoutBox } from '@core/layout/elementGeometry.ts';
import { securityApi } from '@core/security/public.ts';
import { createCarouselNavButtonMarkup, OverflowNavController } from '@core/ui/controls/OverflowNav.ts';
import type { AddThemeManagerCleanup, ThemeManagerHost } from '@pages/settings/controllers/thememanager/contracts.ts';

interface ThemeOptionCarouselMarkup {
    id: string;
    label: string;
    options: string;
}

const THEME_OPTION_CAROUSEL_CLASS = 'theme-option-carousel';

const THEME_NAV_CLASS = `${THEME_OPTION_CAROUSEL_CLASS}-nav`;

const renderThemeOptionCarousel = ({ id, label, options }: ThemeOptionCarouselMarkup): string => `<div class="${THEME_OPTION_CAROUSEL_CLASS}">${createCarouselNavButtonMarkup('left', THEME_NAV_CLASS)}<div id="${id}" class="${THEME_OPTION_CAROUSEL_CLASS}-options" role="group" aria-label="${securityApi.escapeAttribute(label)}">${options}</div>${createCarouselNavButtonMarkup('right', THEME_NAV_CLASS)}</div>`;

const centerPressedThemeOption = (options: HTMLElement): void => {
    const selected = dom.resolve('[aria-pressed="true"]', options);
    if (!(selected instanceof HTMLElement)) {
        return;
    }
    const optionsBox = measureLayoutBox(options);
    const selectedBox = measureLayoutBox(selected);
    const centerDelta = selectedBox.left + selectedBox.width / 2 - optionsBox.left - optionsBox.width / 2;
    scrollByInline(options, inlineDelta(centerDelta, options), 'instant');
};

const setupThemeOptionCarousel = (options: HTMLElement, host: Pick<ThemeManagerHost, 'pageDom' | 'pageResources'>, addCleanup: AddThemeManagerCleanup): void => {
    const carousel = requireClosestElement(options, `.${THEME_OPTION_CAROUSEL_CLASS}`, 'Theme option carousel');
    const leftButton = host.pageDom.requireHTMLElement(`.${THEME_NAV_CLASS}--left`, carousel);
    const rightButton = host.pageDom.requireHTMLElement(`.${THEME_NAV_CLASS}--right`, carousel);
    centerPressedThemeOption(options);
    const overflowNav = new OverflowNavController(options, leftButton, rightButton);
    overflowNav.initialize((target, type, listener, listenerOptions) => host.pageResources.on(target, type, listener, listenerOptions));
    addCleanup(() => overflowNav.dispose());
};

export { renderThemeOptionCarousel, setupThemeOptionCarousel };
