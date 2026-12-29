/* SoAI - Shared UI font choices and CSS families [frontend/assets/ts/core/ui/fontCatalog.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { i18n } from '@core/i18n/index.ts';
import { getComputedStyleStrict } from '@core/environment/public.ts';
import type { TrustedHtml } from '@core/security/public.ts';
import { joinUiHtml, uiAttr, uiAttributes, uiHtml, uiText } from '@core/security/uiHtml.ts';

const FONT_CHOICES = Object.freeze({
    'soai-sans': { family: '--font-family-sans', label: () => i18n.t('chat.characterMap.fonts.soaiSans') },
    'soai-mono': { family: '--font-family-mono', label: () => i18n.t('chat.characterMap.fonts.soaiMono') },
    'atkinson-hyperlegible-next': { family: '--font-family-drawing-atkinson', label: () => 'Atkinson Hyperlegible Next' },
    'barlow-condensed': { family: '--font-family-drawing-barlow-condensed', label: () => 'Barlow Condensed' },
    'archivo-black': { family: '--font-family-drawing-archivo-black', label: () => 'Archivo Black' },
    fraunces: { family: '--font-family-drawing-fraunces', label: () => 'Fraunces' },
    caveat: { family: '--font-family-drawing-caveat', label: () => 'Caveat' },
    'jetbrains-mono': { family: '--font-family-drawing-jetbrains-mono', label: () => 'JetBrains Mono' },
    cinzel: { family: '--font-family-drawing-cinzel', label: () => 'Cinzel' },
    serif: { family: '--font-family-generic-serif', label: () => i18n.t('chat.characterMap.fonts.serif') },
    'sans-serif': { family: '--font-family-generic-sans', label: () => i18n.t('chat.characterMap.fonts.sansSerif') },
    monospace: { family: '--font-family-generic-mono', label: () => i18n.t('chat.characterMap.fonts.monospace') },
    symbols: { family: '--font-family-symbols', label: () => i18n.t('chat.characterMap.fonts.symbols') },
    emoji: { family: '--font-family-emoji', label: () => i18n.t('chat.characterMap.fonts.emoji') }
});

type UiFontId = keyof typeof FONT_CHOICES;
const DEFAULT_UI_FONT: UiFontId = 'soai-sans';

const isUiFontId = (value: string): value is UiFontId => Object.hasOwn(FONT_CHOICES, value);
const CHARACTER_MAP_FONTS: readonly UiFontId[] = Object.freeze(['soai-sans', 'soai-mono', 'serif', 'sans-serif', 'monospace', 'symbols', 'emoji']);
const isCharacterMapFontId = (value: string): value is UiFontId => isUiFontId(value) && CHARACTER_MAP_FONTS.includes(value);

const renderUiFontOptions = (fonts: readonly UiFontId[] = Object.keys(FONT_CHOICES).filter(isUiFontId)): TrustedHtml => joinUiHtml(fonts.map((id) => uiHtml`<option value="${uiAttr(id)}"${uiAttributes({ selected: id === DEFAULT_UI_FONT })} data-modal-localize="text">${uiText(FONT_CHOICES[id].label())}</option>`));

const uiFontFamily = (element: Element, id: UiFontId): string => {
    const family = getComputedStyleStrict(element).getPropertyValue(FONT_CHOICES[id].family).trim();
    if (!family) throw new Error(`Missing CSS font family for ${id}`);
    return family;
};

const uiFontLabel = (id: UiFontId): string => FONT_CHOICES[id].label();

const projectUiFont = (element: HTMLElement, id: UiFontId): void => {
    element.style.setProperty('--font-family-selected', `var(${FONT_CHOICES[id].family})`);
};

export { CHARACTER_MAP_FONTS, DEFAULT_UI_FONT, isCharacterMapFontId, isUiFontId, projectUiFont, renderUiFontOptions, uiFontFamily, uiFontLabel };
export type { UiFontId };
