/* SoAI - Accent color normalization and DOM application [frontend/assets/ts/core/theme/accentColor.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { getComputedStyleStrict } from '@core/environment/public.ts';
import type { JsonValue } from '@core/types/jsonValues.ts';
import { formatHexColor, hslToRgb, parseHexColor, rgbToHsl, type HslColor } from '@core/theme/colorSpace.ts';
import { normalizeRuntimeHexColorCanonicalOrNull } from '@core/theme/hexColor.ts';

type AccentColorTargets = { root: HTMLElement; body?: HTMLElement | null };

const computeAccentVariants = (base: string): { light: string; dark: string } => {
    const baseRgb = parseHexColor(base);
    const baseHsl = rgbToHsl(baseRgb);
    const light: HslColor = {
        hue: baseHsl.hue,
        saturation: Math.min(1, baseHsl.saturation * 1.03),
        lightness: Math.min(0.88, baseHsl.lightness + 0.18)
    };
    const dark: HslColor = {
        hue: baseHsl.hue,
        saturation: Math.min(1, baseHsl.saturation * 1.02),
        lightness: Math.max(0.16, baseHsl.lightness - 0.18)
    };

    return {
        light: formatHexColor(hslToRgb(light)).toLowerCase(),
        dark: formatHexColor(hslToRgb(dark)).toLowerCase()
    };
};

const normalizeAccentColorPreference = (value: JsonValue | undefined): string | null => {
    return normalizeRuntimeHexColorCanonicalOrNull(value);
};

const readDefaultAccentColor = (root: Element): string => {
    const normalized = normalizeAccentColorPreference(getComputedStyleStrict(root).getPropertyValue('--accent-green-default').trim());
    if (!normalized) {
        throw new Error('Theme default accent color must be a valid hex color');
    }
    return normalized;
};

const applyAccentColorToElement = (element: HTMLElement, value: string | null): void => {
    const normalized = normalizeAccentColorPreference(value);
    const style = element.style;

    if (!normalized) {
        style.removeProperty('--accent-green');
        style.removeProperty('--accent-green-light');
        style.removeProperty('--accent-green-dark');
        return;
    }

    const variants = computeAccentVariants(normalized);
    style.setProperty('--accent-green', normalized);
    style.setProperty('--accent-green-light', variants.light);
    style.setProperty('--accent-green-dark', variants.dark);
};

const applyAccentColor = ({ root, body }: AccentColorTargets, value: string | null): void => {
    applyAccentColorToElement(root, value);
    if (body && body !== root) {
        applyAccentColorToElement(body, value);
    }
};

export { applyAccentColor, normalizeAccentColorPreference, readDefaultAccentColor };
