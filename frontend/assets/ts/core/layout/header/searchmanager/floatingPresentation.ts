/* SoAI - Floating mobile presentation of the header search [frontend/assets/ts/core/layout/header/searchmanager/floatingPresentation.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { exitWithPresence, isPresenceExiting, prepareEnterWithPresence } from '@core/animations/presence/public.ts';
import { dom } from '@core/dom/dom.ts';
import { revealWithPresence } from '@core/layout/header/dropdownController.ts';
import { measureVisualViewportBlockEnd } from '@core/layout/elementGeometry.ts';
import { animateWithPresenceTokens, resolveNavigationBackEnterMotions, resolveNavigationBackExitMotions, type NavigationBackGlyphMotion, type PresenceTokenPhase } from '@core/layout/header/navigationBackButton.ts';
import { requireFloatingSearchDom } from '@core/layout/header/searchmanager/dom.ts';
import type { HeaderSearchManagerContract } from '@core/layout/header/searchmanager/types.ts';
import { EMPTY_UI_HTML } from '@core/security/uiHtml.ts';

type FloatingSearchRuntime = Pick<HeaderSearchManagerContract, 'floatingGlyphAnimations' | 'floatingSession' | 'header' | 'requireDom'>;

const PRESENTATION_PROPERTY = '--header-search-presentation';
const VISIBLE_BLOCK_END_PROPERTY = '--header-search-visible-block-end';
const ATOMIC_ATTRIBUTE = 'data-presence-atomic';
const VISUAL_ONLY_ATTRIBUTE = 'data-presence-visual-only';
const STANDARD_FIELD_CLASSES = ['searchbar-container', 'searchbar-container--control'];

const isFloatingPresentation = (container: HTMLElement): boolean => getComputedStyle(container).getPropertyValue(PRESENTATION_PROPERTY).trim() === 'floating';

const syncFloatingSearchViewport = (manager: FloatingSearchRuntime): void => {
    if (!manager.floatingSession) {
        return;
    }
    const { container } = manager.requireDom();
    const blockEnd = measureVisualViewportBlockEnd(container);
    if (blockEnd !== null) {
        dom.setStyle(container, VISIBLE_BLOCK_END_PROPERTY, `${blockEnd}px`);
    }
};

const runGlyphMotions = (manager: FloatingSearchRuntime, motions: NavigationBackGlyphMotion[], phase: PresenceTokenPhase): void => {
    manager.floatingGlyphAnimations.forEach((animation) => animation.cancel());
    manager.floatingGlyphAnimations = motions.flatMap(({ element, frames }) => animateWithPresenceTokens(element, frames, phase) ?? []);
};

const clearFloatingDropdown = (manager: FloatingSearchRuntime, dropdown: HTMLElement): void => {
    dropdown.removeAttribute(ATOMIC_ATTRIBUTE);
    dropdown.removeAttribute(VISUAL_ONLY_ATTRIBUTE);
    manager.header.updateHTML(dropdown, EMPTY_UI_HTML, { escape: false });
    manager.header.addClassName(dropdown, 'u-hidden');
};

const settleFloatingDropdownExit = (manager: FloatingSearchRuntime, dropdown: HTMLElement): void => {
    if (isPresenceExiting(dropdown)) {
        prepareEnterWithPresence(dropdown, false)();
        clearFloatingDropdown(manager, dropdown);
    }
};

const settleFloatingExit = (manager: FloatingSearchRuntime): void => {
    const { input, dropdown } = manager.requireDom();
    const { bar } = requireFloatingSearchDom(manager.header);
    if (!isPresenceExiting(bar)) {
        return;
    }
    prepareEnterWithPresence(bar, false)();
    manager.header.removeClassName(bar, STANDARD_FIELD_CLASSES);
    settleFloatingDropdownExit(manager, dropdown);
    manager.header.updateProperty(input, 'value', '');
};

const enterFloatingSearch = (manager: FloatingSearchRuntime): void => {
    const { container, input, dropdown } = manager.requireDom();
    const { backdrop, back, bar } = requireFloatingSearchDom(manager.header);
    manager.floatingSession = true;
    settleFloatingDropdownExit(manager, dropdown);
    manager.header.updateProperty(input, 'value', '');
    manager.header.addClassName(bar, STANDARD_FIELD_CLASSES);
    const startBar = prepareEnterWithPresence(bar, true, true);
    manager.header.addClassName(container, 'header-search--expanded');
    startBar();
    revealWithPresence(backdrop);
    revealWithPresence(back, false);
    runGlyphMotions(manager, resolveNavigationBackEnterMotions(back), 'enter');
    syncFloatingSearchViewport(manager);
};

const exitFloatingSearch = (manager: FloatingSearchRuntime): void => {
    const { container, input, dropdown } = manager.requireDom();
    const { backdrop, back, bar } = requireFloatingSearchDom(manager.header);
    manager.floatingSession = false;
    runGlyphMotions(manager, resolveNavigationBackExitMotions(back), 'exit');
    manager.header.removeClassName(container, 'header-search--expanded');
    exitWithPresence(bar, 'flex', () => {
        manager.header.updateProperty(input, 'value', '');
        manager.header.updateProperty(input, 'disabled', true);
        manager.header.removeClassName(bar, STANDARD_FIELD_CLASSES);
        dom.setStyle(container, VISIBLE_BLOCK_END_PROPERTY, null);
    });
    if (dropdown.classList.contains('u-hidden')) {
        clearFloatingDropdown(manager, dropdown);
    } else {
        dropdown.setAttribute(ATOMIC_ATTRIBUTE, '');
        dropdown.setAttribute(VISUAL_ONLY_ATTRIBUTE, '');
        exitWithPresence(dropdown, null, () => clearFloatingDropdown(manager, dropdown));
    }
    manager.header.addClassName(backdrop, 'u-hidden');
    manager.header.addClassName(back, 'u-hidden');
};

const isFloatingSearchExiting = (manager: Pick<FloatingSearchRuntime, 'header'>): boolean => {
    const bar = manager.header.getDom('searchBar');
    return bar !== null && isPresenceExiting(bar);
};

export { enterFloatingSearch, exitFloatingSearch, isFloatingPresentation, isFloatingSearchExiting, settleFloatingExit, syncFloatingSearchViewport };
