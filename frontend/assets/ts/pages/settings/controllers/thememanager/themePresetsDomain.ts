/* SoAI - Settings theme preset catalog [frontend/assets/ts/pages/settings/controllers/thememanager/themePresetsDomain.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { i18n } from '@core/i18n/index.ts';
import type { DefaultWallpaperId } from '@core/theme/defaultWallpapers.ts';

type ThemePresetId = 'soai' | 'lime' | 'ember' | 'starlight' | 'river' | 'forest' | 'violet' | 'harbor' | 'graphite' | 'canopy';

interface ThemePresetValues {
    accentColor: string | null;
    surfaceColor: string | null;
    defaultWallpaper: DefaultWallpaperId | null;
    wallpaperOverlay: number;
}

interface ThemePresetAppliedState extends ThemePresetValues {
    solidBackground: string | null;
    customWallpaper: boolean;
}

interface ThemePreset extends ThemePresetValues {
    id: ThemePresetId;
    label: () => string;
}

const THEME_PRESETS: readonly ThemePreset[] = Object.freeze([
    { id: 'soai', defaultWallpaper: null, accentColor: null, surfaceColor: null, wallpaperOverlay: 0, label: () => i18n.t('settings.style.presets.names.soai') },
    { id: 'lime', defaultWallpaper: 1, accentColor: '#8cc63f', surfaceColor: '#516f21', wallpaperOverlay: 20, label: () => i18n.t('settings.style.presets.names.lime') },
    { id: 'ember', defaultWallpaper: 2, accentColor: '#f59e42', surfaceColor: '#925019', wallpaperOverlay: 20, label: () => i18n.t('settings.style.presets.names.ember') },
    { id: 'starlight', defaultWallpaper: 3, accentColor: '#7c9cff', surfaceColor: '#525ca1', wallpaperOverlay: 0, label: () => i18n.t('settings.style.presets.names.starlight') },
    { id: 'river', defaultWallpaper: 4, accentColor: '#e3918a', surfaceColor: '#4f5f85', wallpaperOverlay: 15, label: () => i18n.t('settings.style.presets.names.river') },
    { id: 'forest', defaultWallpaper: 5, accentColor: '#c9a94b', surfaceColor: '#71640b', wallpaperOverlay: 10, label: () => i18n.t('settings.style.presets.names.forest') },
    { id: 'violet', defaultWallpaper: 7, accentColor: '#a78bfa', surfaceColor: '#6d5398', wallpaperOverlay: 10, label: () => i18n.t('settings.style.presets.names.violet') },
    { id: 'harbor', defaultWallpaper: 8, accentColor: '#4f8ef7', surfaceColor: '#1f6a96', wallpaperOverlay: 10, label: () => i18n.t('settings.style.presets.names.harbor') },
    { id: 'graphite', defaultWallpaper: 10, accentColor: '#8fa3b8', surfaceColor: '#546577', wallpaperOverlay: 15, label: () => i18n.t('settings.style.presets.names.graphite') },
    { id: 'canopy', defaultWallpaper: 11, accentColor: '#e6a23c', surfaceColor: '#3b6e3f', wallpaperOverlay: 20, label: () => i18n.t('settings.style.presets.names.canopy') }
]);

const requireThemePreset = (id: string): ThemePreset => {
    const preset = THEME_PRESETS.find((candidate) => candidate.id === id);
    if (!preset) {
        throw new RangeError(`Unknown theme preset ${id}`);
    }
    return preset;
};

const matchesThemePreset = (preset: ThemePresetValues, applied: ThemePresetAppliedState, defaultAccentColor: string, includesBackground: boolean): boolean => {
    const colorsMatch = (applied.accentColor ?? defaultAccentColor) === (preset.accentColor ?? defaultAccentColor) && applied.surfaceColor === preset.surfaceColor;
    return colorsMatch && (!includesBackground || (!applied.customWallpaper && applied.solidBackground === null && applied.defaultWallpaper === preset.defaultWallpaper && applied.wallpaperOverlay === preset.wallpaperOverlay));
};

export { matchesThemePreset, requireThemePreset, THEME_PRESETS };
export type { ThemePreset, ThemePresetAppliedState, ThemePresetId, ThemePresetValues };
