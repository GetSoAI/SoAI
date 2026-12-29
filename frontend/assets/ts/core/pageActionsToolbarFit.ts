/* SoAI - Inline page toolbar measurement while overflow is open [frontend/assets/ts/core/pageActionsToolbarFit.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { dom } from '@core/dom/dom.ts';
import { getComputedStyleStrict } from '@core/environment/public.ts';
import { measureLayoutBox } from '@core/layout/elementGeometry.ts';
import { PAGE_TOOLBAR_MENU_SELECTOR } from '@core/routing/pages/pageActions.ts';

const requiredToolbarWidth = (header: HTMLElement, title: HTMLElement, menu: HTMLElement): number => {
    const style = getComputedStyleStrict(header);
    const gap = parseFloat(style.columnGap || style.gap) || 0;
    let titleWidth = title.scrollWidth;
    if (dom.resolve('.page-header-stats-summary:not(:empty)', title)) {
        const heading = dom.resolve('.page-header-title', title);
        if (!(heading instanceof HTMLElement)) throw new Error('Header statistics require a page title');
        const range = heading.ownerDocument.createRange();
        range.selectNodeContents(heading);
        const icon = dom.resolve('.page-header-icon', title);
        const iconWidth = icon ? measureLayoutBox(icon).width : 0;
        const titleStyle = getComputedStyleStrict(title);
        const iconGap = iconWidth > 0 ? parseFloat(titleStyle.columnGap || titleStyle.gap) || 0 : 0;
        const toggle = dom.resolve('.page-header-stats-summary--chevron', title);
        const toggleWidth = toggle && toggle.parentElement ? measureLayoutBox(toggle).width + (parseFloat(getComputedStyleStrict(toggle.parentElement).columnGap) || 0) : 0;
        const contentWidth = measureLayoutBox(range).width + iconWidth + iconGap + toggleWidth;
        titleWidth = heading.dataset['pageHeaderTitleMiddleEllipsis'] === 'true' ? Math.min(titleWidth, contentWidth) : contentWidth;
    }
    return Math.ceil(titleWidth + menu.scrollWidth + gap);
};

const measureOpenToolbarWidth = (header: HTMLElement): number => {
    const probe = header.cloneNode(true);
    if (!(probe instanceof HTMLElement)) throw new Error('Page header measurement requires an HTML element');
    const title = dom.resolve('.page-header-title-section', probe);
    const wrapper = dom.resolve('.page-actions--dropdown', probe);
    const menu = dom.resolve(PAGE_TOOLBAR_MENU_SELECTOR, probe);
    if (!(title instanceof HTMLElement && wrapper instanceof HTMLElement && menu instanceof HTMLElement)) throw new Error('Page header measurement requires the title and actions');
    probe.classList.add('page-header--measuring-actions');
    probe.inert = true;
    probe.setAttribute('data-presence-suspended', '');
    wrapper.classList.remove('page-actions--dropdown');
    menu.classList.remove('command-menu', 'page-actions__menu--open');
    menu.removeAttribute('popover');
    for (const element of dom.resolveAll('[id]', probe)) element.removeAttribute('id');
    for (const element of dom.resolveAll('.command-menu__heading, .command-menu__select-trigger, .command-menu__choices', menu)) element.remove();
    for (const element of dom.resolveAll('[data-presence-state="exiting"]', menu)) element.classList.add('u-hidden');
    dom.setStyle(probe, 'inline-size', getComputedStyleStrict(header).inlineSize);
    header.after(probe);
    try {
        dom.flush();
        return requiredToolbarWidth(probe, title, menu);
    } finally {
        probe.remove();
    }
};

export { measureOpenToolbarWidth, requiredToolbarWidth };
