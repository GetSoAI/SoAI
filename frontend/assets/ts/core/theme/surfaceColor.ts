/* SoAI - Surface color normalization and DOM application [frontend/assets/ts/core/theme/surfaceColor.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import type { JsonValue } from '@core/types/jsonValues.ts';
import { formatHexColor, oklchToRgb, parseHexColor, rgbToOklch } from '@core/theme/colorSpace.ts';
import { normalizeRuntimeHexColorCanonicalOrNull } from '@core/theme/hexColor.ts';

type SurfaceColorTargets = { root: HTMLElement; body?: HTMLElement | null };
type SurfaceTintTheme = 'light' | 'dark';
type SurfaceTints = Readonly<Record<SurfaceTintTheme, string>>;

const SURFACE_TINT_THEMES: readonly SurfaceTintTheme[] = ['light', 'dark'];
const SURFACE_TINT_LIGHTNESS: Readonly<Record<SurfaceTintTheme, number>> = { light: 0.86, dark: 0.3 };
const SURFACE_TINT_CHROMA_MAX: Readonly<Record<SurfaceTintTheme, number>> = { light: 0.1, dark: 0.12 };

const SURFACE_USER_TINT_PROPERTIES: Readonly<Record<SurfaceTintTheme, string>> = { light: '--surface-user-tint-light', dark: '--surface-user-tint-dark' };
const SURFACE_USER_TINT_ENABLED_PROPERTY = '--surface-user-tint-enabled';

const normalizeSurfaceColorPreference = (value: JsonValue | undefined): string | null => {
    return normalizeRuntimeHexColorCanonicalOrNull(value);
};

const resolveSurfaceTints = (hex: string): SurfaceTints => {
    const { chroma, hue } = rgbToOklch(parseHexColor(hex));
    const resolveTint = (theme: SurfaceTintTheme): string => formatHexColor(oklchToRgb({ lightness: SURFACE_TINT_LIGHTNESS[theme], chroma: Math.min(chroma, SURFACE_TINT_CHROMA_MAX[theme]), hue })).toLowerCase();
    return { light: resolveTint('light'), dark: resolveTint('dark') };
};

const applySurfaceColorToElement = (element: HTMLElement, value: string | null): void => {
    const normalized = normalizeSurfaceColorPreference(value);
    const style = element.style;

    if (!normalized) {
        for (const theme of SURFACE_TINT_THEMES) style.removeProperty(SURFACE_USER_TINT_PROPERTIES[theme]);
        style.removeProperty(SURFACE_USER_TINT_ENABLED_PROPERTY);
        return;
    }

    const tints = resolveSurfaceTints(normalized);
    for (const theme of SURFACE_TINT_THEMES) style.setProperty(SURFACE_USER_TINT_PROPERTIES[theme], tints[theme]);
    style.setProperty(SURFACE_USER_TINT_ENABLED_PROPERTY, '1');
};

const applySurfaceColor = ({ root, body }: SurfaceColorTargets, value: string | null): void => {
    applySurfaceColorToElement(root, value);
    if (body && body !== root) {
        applySurfaceColorToElement(body, value);
    }
};

export { applySurfaceColor, normalizeSurfaceColorPreference, resolveSurfaceTints, SURFACE_TINT_THEMES };
export type { SurfaceTints, SurfaceTintTheme };
