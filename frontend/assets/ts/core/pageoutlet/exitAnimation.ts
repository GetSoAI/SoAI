/* SoAI - Shared page outlet exit animation [frontend/assets/ts/core/pageoutlet/exitAnimation.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { inlineDelta } from '@core/layout/direction.ts';

type PageAnimationType = 'fade' | 'slide' | 'scale' | 'zoom' | 'lateral';

interface ExitAnimationStartState {
    opacity: string;
    transform: string;
}

const readCssNumber = (style: CSSStyleDeclaration, property: string): number => {
    const value = Number.parseFloat(style.getPropertyValue(property).trim());
    if (!Number.isFinite(value)) {
        throw new Error(`Page exit animation requires numeric CSS token ${property}`);
    }
    return value;
};

const readCssDurationMs = (style: CSSStyleDeclaration, property: string): number => {
    const value = style.getPropertyValue(property).trim().split(',')[0]?.trim() ?? '';
    if (value.endsWith('ms')) {
        const parsed = Number.parseFloat(value.slice(0, -2));
        if (Number.isFinite(parsed)) {
            return parsed;
        }
    }
    if (value.endsWith('s')) {
        const parsed = Number.parseFloat(value.slice(0, -1));
        if (Number.isFinite(parsed)) {
            return parsed * 1000;
        }
    }
    throw new Error(`Page exit animation requires duration CSS token ${property}`);
};

const resolveExitAnimationType = (section: Element): PageAnimationType => {
    const value = section.ownerDocument.documentElement.getAttribute('data-page-animation');
    if (value === 'fade' || value === 'slide' || value === 'scale' || value === 'zoom' || value === 'lateral') {
        return value;
    }
    throw new Error('Page exit animation requires a valid data-page-animation value');
};

const resolveTargetTransform = (animationType: PageAnimationType, section: Element): string => {
    if (animationType === 'scale') {
        return 'scale(0.98)';
    }
    if (animationType === 'zoom') {
        return 'scale(0.96)';
    }
    if (animationType === 'lateral') {
        return `translateX(${inlineDelta(-16, section)}px)`;
    }
    if (animationType === 'fade') {
        return 'none';
    }
    return 'translateY(-8px)';
};

const buildExitKeyframes = (startState: ExitAnimationStartState, animationType: PageAnimationType, section: Element): Keyframe[] => {
    return [
        {
            opacity: startState.opacity,
            transform: startState.transform
        },
        {
            opacity: '0',
            transform: resolveTargetTransform(animationType, section)
        }
    ];
};

const captureExitAnimationStartState = (style: CSSStyleDeclaration): ExitAnimationStartState => {
    return {
        opacity: style.opacity || '1',
        transform: style.transform && style.transform !== 'none' ? style.transform : 'none'
    };
};

const startPageExitAnimations = (section: Element, panel: Element | null): Animation[] => {
    const panelOpacity = panel ? getComputedStyle(panel).opacity : null;
    const style = getComputedStyle(section);
    const startState = captureExitAnimationStartState(style);
    const animationType = resolveExitAnimationType(section);
    const duration = readCssDurationMs(style, '--effect-page-exit-duration');
    const factor = animationType === 'scale' ? readCssNumber(style, '--effect-scale-duration-factor') : 1;
    const easing = style.getPropertyValue('--ease-in').trim();
    if (!easing) {
        throw new Error('Page exit animation requires CSS token --ease-in');
    }
    const timing: KeyframeAnimationOptions = { duration: duration * factor, easing, fill: 'forwards' };
    const animation = section.animate(buildExitKeyframes(startState, animationType, section), timing);
    if (!panel || panelOpacity === null) return [animation];
    try {
        const fade = panel.animate([{ opacity: panelOpacity }, { opacity: '0' }], timing);
        return [animation, fade];
    } catch (error) {
        animation.cancel();
        throw error;
    }
};

export { startPageExitAnimations };
