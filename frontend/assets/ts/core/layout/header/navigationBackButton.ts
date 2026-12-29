/* SoAI - Shared hamburger-to-back navigation button glyphs and motion [frontend/assets/ts/core/layout/header/navigationBackButton.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { parseMaxCssDurationMs } from '@core/animations/parseMaxCssDurationMs.ts';
import { scaleAnimationDurationMs } from '@core/animations/speed.ts';
import { requireRootHTMLElement } from '@core/dom/typedElementResolver.ts';
import type { TrustedHtml } from '@core/security/public.ts';
import { uiHtml } from '@core/security/uiHtml.ts';
import { getIconSync } from '@core/ui/icons/iconservice/public.ts';

type PresenceTokenPhase = 'enter' | 'exit';

interface NavigationBackGlyphMotion {
    element: HTMLElement;
    frames: Keyframe[];
}

const MENU_GLYPH_SELECTOR = '.navigation-back-glyph--menu';
const BACK_GLYPH_SELECTOR = '.navigation-back-glyph--back';

const renderNavigationBackIcon = (): TrustedHtml => uiHtml`<span class="navigation-back-icon" aria-hidden="true"><span class="navigation-back-glyph navigation-back-glyph--menu">${getIconSync('menu', { size: 22 })}</span><span class="navigation-back-glyph navigation-back-glyph--back">${getIconSync('arrow-left', { size: 22 })}</span></span>`;

const animateWithPresenceTokens = (element: HTMLElement, frames: Keyframe[], phase: PresenceTokenPhase): Animation | null => {
    const view = element.ownerDocument.defaultView;
    if (!view) throw new Error('Presence token animation requires an owning window');
    if (element.ownerDocument.visibilityState === 'hidden') return null;
    const style = view.getComputedStyle(element);
    const duration = scaleAnimationDurationMs(parseMaxCssDurationMs(style.getPropertyValue(phase === 'enter' ? '--presence-enter-duration' : '--presence-exit-duration')), element);
    if (!duration) return null;
    return element.animate(frames, { duration, easing: style.getPropertyValue(phase === 'enter' ? '--presence-enter-ease' : '--presence-exit-ease').trim(), fill: phase === 'exit' ? 'both' : 'backwards' });
};

const resolveNavigationBackEnterMotions = (root: HTMLElement): NavigationBackGlyphMotion[] => [
    {
        element: requireRootHTMLElement(root, MENU_GLYPH_SELECTOR, 'Navigation menu glyph'),
        frames: [
            { opacity: 1, transform: 'none' },
            { opacity: 0, transform: 'rotate(-45deg)' }
        ]
    },
    {
        element: requireRootHTMLElement(root, BACK_GLYPH_SELECTOR, 'Navigation Back glyph'),
        frames: [
            { opacity: 0, transform: 'rotate(45deg)' },
            { opacity: 1, transform: 'none' }
        ]
    }
];

const resolveNavigationBackExitMotions = (root: HTMLElement): NavigationBackGlyphMotion[] => {
    const view = root.ownerDocument.defaultView;
    if (!view) throw new Error('Navigation Back motion requires an owning window');
    return [
        { element: requireRootHTMLElement(root, MENU_GLYPH_SELECTOR, 'Navigation menu glyph'), opacity: '1', transform: 'none' },
        { element: requireRootHTMLElement(root, BACK_GLYPH_SELECTOR, 'Navigation Back glyph'), opacity: '0', transform: 'rotate(45deg)' }
    ].map(({ element, opacity, transform }) => {
        const style = view.getComputedStyle(element);
        return {
            element,
            frames: [
                { opacity: style.opacity, transform: style.transform },
                { opacity, transform }
            ]
        };
    });
};

export { animateWithPresenceTokens, renderNavigationBackIcon, resolveNavigationBackEnterMotions, resolveNavigationBackExitMotions };
export type { NavigationBackGlyphMotion, PresenceTokenPhase };
