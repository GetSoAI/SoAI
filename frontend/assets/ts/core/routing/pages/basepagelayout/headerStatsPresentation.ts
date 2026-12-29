/* SoAI - Live header statistics presentation and shared transition ownership [frontend/assets/ts/core/routing/pages/basepagelayout/headerStatsPresentation.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { renderContentImmediately, transitionContentElements } from '@core/animations/contentFadeTransition.ts';
import { animatePresenceMorph, insertWithPresence, measurePresenceSize, readPresenceTokens, setPresenceHidden, stopPresenceAnimation } from '@core/animations/presence/public.ts';
import { cancelReorderMotion, captureReorderMotion } from '@core/animations/reorderMotion.ts';
import { animateHeaderStatsCountUp, stopHeaderStatsCountUp } from '@core/routing/pages/basepagelayout/headerStatsCountUp.ts';
import { dom } from '@core/dom/dom.ts';
import { applyHeaderStatsLayout } from '@core/headerStatsLayout.ts';
import { i18n } from '@core/i18n/index.ts';
import type { BasePageLayoutHost } from '@core/routing/pages/basepagelayout/contracts.ts';
import { HEADER_STAT_CARD_SELECTOR, HEADER_STAT_CARD_SUPPRESSED_CLASS } from '@core/routing/pages/basepagelayout/headerStats.ts';
import { setTooltipText } from '@core/ui/tooltips/tooltipAttributes.ts';

const bindHeaderStatsPresentation = (host: BasePageLayoutHost, container: HTMLElement): (() => void) => {
    const panel = container.closest('.page-header-panel');
    const home = panel ? dom.resolve('.page-header-stats-home', panel) : null;
    const summary = panel ? dom.resolve('.page-header-stats-summary', panel) : null;
    const toggle = dom.resolve('[data-header-stats-toggle]', container);
    if (!(panel instanceof HTMLElement) || !(home instanceof HTMLElement) || !(summary instanceof HTMLElement) || !(toggle instanceof HTMLButtonElement)) return () => {};
    const description = dom.resolve('[data-header-stats-description]', panel);
    const fadeElements = description instanceof HTMLElement ? [container, description] : [container];
    let collapsed = panel.dataset['statsCollapsed'] === 'true';
    let requestedCollapsed = collapsed;
    let disposed = false;

    const syncToggleHost = (): void => {
        if (disposed) return;
        const cards = dom.resolveAll(HEADER_STAT_CARD_SELECTOR, container);
        const firstCard = cards.find((card) => !card.classList.contains(HEADER_STAT_CARD_SUPPRESSED_CLASS));
        for (const card of cards) card.classList.toggle('page-header-stat-toggle-host', card === firstCard);
        if (!(firstCard instanceof HTMLElement) || collapsed) return;
        const existingActions = dom.resolve('.ui-page-header-stats__card-action', firstCard);
        let actions: HTMLElement;
        if (existingActions instanceof HTMLElement) actions = existingActions;
        else {
            actions = firstCard.ownerDocument.createElement('div');
            actions.className = 'ui-page-header-stats__card-action';
            actions.setAttribute('data-presence', '');
            actions.setAttribute('data-presence-atomic', '');
            insertWithPresence(firstCard, actions, firstCard.firstChild, false);
        }
        if (toggle.parentElement !== actions) insertWithPresence(actions, toggle, actions.firstChild, false);
    };

    const syncState = (): void => {
        toggle.setAttribute('aria-expanded', String(!collapsed));
        const label = i18n.t('common.collapse');
        toggle.setAttribute('aria-label', label);
        setTooltipText(toggle, label);
        description?.setAttribute('aria-hidden', String(collapsed));
        description?.setAttribute('aria-expanded', String(!collapsed));
        for (const actions of dom.resolveAll('.ui-page-header-stats__card-action', container)) {
            if (actions instanceof HTMLElement) setPresenceHidden(actions, collapsed, { animate: false });
        }
        syncToggleHost();
        applyHeaderStatsLayout(container);
    };

    const applyPresentation = (nextCollapsed: boolean, animate = true): void => {
        if (disposed) return;
        if (nextCollapsed) stopHeaderStatsCountUp(container);
        const before = measurePresenceSize(panel);
        const headerMotion = animate ? captureReorderMotion(panel, null, [], '.page-header-title, .page-header-icon, .page-header > .page-actions') : null;
        stopPresenceAnimation(panel);
        if (!animate) cancelReorderMotion(panel);
        const activeElement = container.ownerDocument.activeElement;
        const controlFocused = activeElement === toggle || activeElement === summary || (description !== null && activeElement === description);
        const focused = activeElement instanceof HTMLElement && container.contains(activeElement) ? activeElement : null;
        collapsed = nextCollapsed;
        if (!collapsed) summary.classList.remove('page-header-stats-summary--chevron');
        panel.dataset['statsCollapsed'] = String(collapsed);
        container.dataset['statsSummary'] = String(collapsed);
        insertWithPresence(collapsed ? summary : home, container, null, false);
        syncState();
        if (controlFocused) (collapsed ? summary : toggle).focus({ preventScroll: true });
        else if (focused && !focused.closest('[hidden]')) focused.focus({ preventScroll: true });
        const after = measurePresenceSize(panel);
        if (animate && before && after) animatePresenceMorph(panel, before, after, { anchorBottomChild: dom.resolve(':scope > .page-header-tabs-container', panel), fadeChildren: false, preserveWrapping: true, preserveOverflow: true });
        headerMotion?.play(panel, false);
        if (animate && !nextCollapsed) animateHeaderStatsCountUp(container);
    };

    const changePresentation = (): void => {
        requestedCollapsed = !requestedCollapsed;
        host.services.saveToStorage(`header_stats_collapsed_${host.pageId}`, requestedCollapsed);
        const motion = readPresenceTokens(panel);
        transitionContentElements({
            elements: fadeElements,
            subtree: false,
            render: () => applyPresentation(requestedCollapsed),
            motion: {
                exitDurationMs: motion.exitDurationMs,
                enterDurationMs: motion.morphDurationMs,
                enterEasing: motion.enterEasing,
                delayMs: 0,
                translateFrom: requestedCollapsed ? '0 var(--space-2)' : '0 calc(-1 * var(--space-2))'
            }
        });
    };

    const settlePresentation = (): void => {
        if (container.ownerDocument.visibilityState === 'hidden') stopHeaderStatsCountUp(container);
        renderContentImmediately({ elements: fadeElements, subtree: false, render: () => applyPresentation(requestedCollapsed, false) });
    };

    syncState();
    const releaseClick = host.on(panel, 'click', (event) => {
        if (!(event.target instanceof Element)) return;
        const collapseRequested = !collapsed && (event.target.closest('[data-header-stats-toggle]') === toggle || (description !== null && description.contains(event.target)));
        const expandRequested = collapsed && summary.contains(event.target) && !event.target.closest('button, a, input, select, textarea, [contenteditable="true"]');
        if (!collapseRequested && !expandRequested) return;
        event.preventDefault();
        event.stopPropagation();
        changePresentation();
    });
    const releaseKeyboard = host.on(panel, 'keydown', (event) => {
        const textControlActive = collapsed ? event.target === summary : description !== null && event.target === description;
        if (!(event instanceof KeyboardEvent) || !textControlActive || (event.key !== 'Enter' && event.key !== ' ')) return;
        event.preventDefault();
        event.stopPropagation();
        changePresentation();
    });
    const releaseVisibility = host.on(container.ownerDocument, 'visibilitychange', () => {
        if (container.ownerDocument.visibilityState === 'hidden') settlePresentation();
    });
    const mutationObserver = new MutationObserver(syncToggleHost);
    mutationObserver.observe(container, { attributes: true, subtree: true, attributeFilter: ['class'], childList: true });
    return () => {
        disposed = true;
        releaseClick();
        releaseKeyboard();
        releaseVisibility();
        mutationObserver.disconnect();
        stopHeaderStatsCountUp(container);
        renderContentImmediately({ elements: fadeElements, subtree: false, render: () => {} });
        stopPresenceAnimation(panel);
        cancelReorderMotion(panel);
    };
};

export { bindHeaderStatsPresentation };
