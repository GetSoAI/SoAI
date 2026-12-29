/* SoAI - Settings theme style preset controller [frontend/assets/ts/pages/settings/controllers/thememanager/styleController.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { optionalClosestElement, requireTrimmedDataAttribute } from '@core/dom/attributes.ts';
import { dom } from '@core/dom/dom.ts';
import { getDocumentElement, getEventHub } from '@core/environment/public.ts';
import { normalizeAccentColorPreference, readDefaultAccentColor } from '@core/theme/accentColor.ts';
import { normalizeSurfaceColorPreference, resolveSurfaceTints, SURFACE_TINT_THEMES } from '@core/theme/surfaceColor.ts';
import { UI_IDS } from '@features/settings/public.ts';
import { commitPresetBackground } from '@pages/settings/controllers/thememanager/backgroundSelection.ts';
import type { AddThemeManagerCleanup, ThemeManagerHost } from '@pages/settings/controllers/thememanager/contracts.ts';
import { matchesThemePreset, requireThemePreset, type ThemePreset, type ThemePresetAppliedState } from '@pages/settings/controllers/thememanager/themePresetsDomain.ts';
import { setupThemeOptionCarousel } from '@pages/settings/controllers/thememanager/themeOptionCarouselWidget.ts';
import { setupWallpaperThumbnailLoading } from '@pages/settings/controllers/thememanager/wallpaperThumbnailState.ts';
import { requireUiPrefsWallpaperOverlay } from '@pages/settings/controllers/uiprefs/guards.ts';

interface ThemeStyleControllerDependencies {
    host: ThemeManagerHost;
    addCleanup: AddThemeManagerCleanup;
    syncThemeProjections: () => void;
    selectBackground: (commit: () => void) => void;
}

const PRESET_OPTION_SELECTOR = '.style-preset';

const readPresetOption = (option: Element): ThemePreset => requireThemePreset(requireTrimmedDataAttribute(option, 'themePresetId', 'Theme preset option'));

const paintPresetOption = (option: HTMLElement, preset: ThemePreset): void => {
    if (preset.accentColor !== null) option.style.setProperty('--style-preset-accent', preset.accentColor);
    if (preset.surfaceColor === null) return;
    const tints = resolveSurfaceTints(preset.surfaceColor);
    for (const theme of SURFACE_TINT_THEMES) option.style.setProperty(`--style-preset-tint-${theme}`, tints[theme]);
};

class ThemeStyleController {
    readonly #host: ThemeManagerHost;
    readonly #addCleanup: AddThemeManagerCleanup;
    readonly #syncThemeProjections: () => void;
    readonly #selectBackground: (commit: () => void) => void;
    #presetOptions: readonly HTMLElement[] = [];

    constructor({ host, addCleanup, syncThemeProjections, selectBackground }: ThemeStyleControllerDependencies) {
        this.#host = host;
        this.#addCleanup = addCleanup;
        this.#syncThemeProjections = syncThemeProjections;
        this.#selectBackground = selectBackground;
    }

    setupEventListeners(): void {
        const presets = this.#host.pageDom.requireHTMLElement(UI_IDS.THEME_PRESET_OPTIONS);
        this.#presetOptions = dom.resolveAll(PRESET_OPTION_SELECTOR, presets).map((option) => {
            if (!(option instanceof HTMLElement)) {
                throw new TypeError('Theme preset option must be an HTMLElement');
            }
            paintPresetOption(option, readPresetOption(option));
            return option;
        });
        this.sync();
        setupThemeOptionCarousel(presets, this.#host, this.#addCleanup);
        setupWallpaperThumbnailLoading(presets, PRESET_OPTION_SELECTOR, this.#host.pageResources, this.#addCleanup);
        this.#addCleanup(
            this.#host.pageResources.on(presets, 'click', (event: Event) => {
                const option = event.target instanceof Element ? optionalClosestElement(event.target, PRESET_OPTION_SELECTOR, presets) : null;
                if (option !== null) {
                    this.#applyPreset(readPresetOption(option));
                }
            })
        );
        this.#addCleanup(this.#host.uiPrefs.onChange(() => this.sync()));
        this.#addCleanup(this.#host.pageResources.on(getEventHub(), 'themeChanged', () => this.sync()));
    }

    sync(): void {
        const includesBackground = this.#host.canManageWallpaper();
        const applied = this.#readAppliedState();
        const defaultAccentColor = readDefaultAccentColor(getDocumentElement());
        for (const option of this.#presetOptions) {
            option.setAttribute('aria-pressed', String(matchesThemePreset(readPresetOption(option), applied, defaultAccentColor, includesBackground)));
        }
    }

    #readAppliedState(): ThemePresetAppliedState {
        return {
            accentColor: normalizeAccentColorPreference(this.#host.uiPrefs.get('accentColor')),
            surfaceColor: normalizeSurfaceColorPreference(this.#host.uiPrefs.get('surfaceColor')),
            wallpaperOverlay: requireUiPrefsWallpaperOverlay(this.#host.uiPrefs.get('wallpaperOverlay')),
            defaultWallpaper: this.#host.storage.getDefaultWallpaper(),
            solidBackground: this.#host.storage.getSolidBackground(),
            customWallpaper: this.#host.getWallpaperPresence() === 'present'
        };
    }

    #applyPreset(preset: ThemePreset): void {
        if (!this.#host.canManageWallpaper()) {
            this.#commitPresetColors(preset);
            this.#syncThemeProjections();
            return;
        }
        this.#selectBackground(() => {
            this.#commitPresetColors(preset);
            this.#host.storage.setWallpaperOverlay(preset.wallpaperOverlay);
            this.#host.uiPrefs.commit('wallpaperOverlay', preset.wallpaperOverlay);
            commitPresetBackground(this.#host, preset.defaultWallpaper);
        });
    }

    #commitPresetColors(preset: ThemePreset): void {
        const { storage, uiPrefs } = this.#host;
        storage.setAccentColor(preset.accentColor);
        uiPrefs.commit('accentColor', preset.accentColor);
        storage.setSurfaceColor(preset.surfaceColor);
        uiPrefs.commit('surfaceColor', preset.surfaceColor);
    }
}

export { ThemeStyleController };
