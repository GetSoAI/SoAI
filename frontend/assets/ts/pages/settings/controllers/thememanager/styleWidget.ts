/* SoAI - Settings theme style widget [frontend/assets/ts/pages/settings/controllers/thememanager/styleWidget.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { CSS_CLASSES } from '@core/cssConstants.ts';
import { i18n } from '@core/i18n/index.ts';
import { securityApi } from '@core/security/public.ts';
import { renderSettingItem, renderSettingsGroup, renderSettingsSubgroup } from '@core/settings/settingsMarkup.ts';
import { resolveDefaultWallpaperThumbnailUrl } from '@core/theme/defaultWallpapers.ts';
import { getIconSync } from '@core/ui/icons/iconservice/public.ts';
import { renderIconSlot } from '@core/ui/icons/view.ts';
import { UI_IDS } from '@features/settings/public.ts';
import { renderThemeOptionCarousel } from '@pages/settings/controllers/thememanager/themeOptionCarouselWidget.ts';
import { THEME_PRESETS, type ThemePreset } from '@pages/settings/controllers/thememanager/themePresetsDomain.ts';

const THEME_PRESET_SCENE_MARKUP =
    '<span class="style-preset-app"><span class="style-preset-header"><span class="style-preset-nav"></span><span class="style-preset-line style-preset-line--heading"></span><span class="style-preset-actions"><span class="style-preset-nav"></span><span class="style-preset-nav"></span><span class="style-preset-nav"></span></span></span><span class="style-preset-rail"><span class="style-preset-logo"></span><span class="style-preset-nav style-preset-nav--active"></span><span class="style-preset-nav"></span><span class="style-preset-nav"></span><span class="style-preset-nav"></span></span><span class="style-preset-cards"><span class="style-preset-card style-preset-card--stats"><span class="style-preset-card-head"><span class="style-preset-line style-preset-line--title"></span></span><span class="style-preset-card-body"><span class="style-preset-stat"><span class="style-preset-stat-value"></span><span class="style-preset-line style-preset-line--short"></span></span><span class="style-preset-stat"><span class="style-preset-stat-value"></span><span class="style-preset-line style-preset-line--short"></span></span></span></span><span class="style-preset-card"><span class="style-preset-card-head"><span class="style-preset-line style-preset-line--title"></span></span><span class="style-preset-card-body"><span class="style-preset-days"><span class="style-preset-day"></span><span class="style-preset-day style-preset-day--today"></span><span class="style-preset-day"></span><span class="style-preset-day"></span><span class="style-preset-day"></span></span></span></span><span class="style-preset-card style-preset-card--wide"><span class="style-preset-card-head"><span class="style-preset-line style-preset-line--title"></span></span><span class="style-preset-card-body"><span class="style-preset-row"><span class="style-preset-line"></span><span class="style-preset-badge"></span></span><span class="style-preset-row"><span class="style-preset-line"></span><span class="style-preset-badge"></span></span></span></span></span></span>';

const renderThemePresetWallpaper = (preset: ThemePreset): string => {
    if (preset.defaultWallpaper === null) {
        return '<span class="style-preset-wallpaper style-preset-wallpaper--default"></span>';
    }
    return `<img class="style-preset-wallpaper" src="${securityApi.escapeAttribute(resolveDefaultWallpaperThumbnailUrl(preset.defaultWallpaper))}" alt="" loading="lazy" decoding="async">`;
};

const renderThemePreset = (preset: ThemePreset): string => {
    const name = preset.label();
    const label = securityApi.escapeAttribute(name);
    const loadsThumbnail = preset.defaultWallpaper !== null;
    const busyClass = loadsThumbnail ? ` ${CSS_CLASSES.BUSY_CONTROL}` : '';
    const busyAttributes = loadsThumbnail ? ' data-busy-spinner="overlay" aria-busy="true"' : '';
    const check = renderIconSlot(getIconSync('check', { size: 14, strokeWidth: 2.5, attributes: { 'aria-hidden': 'true', focusable: 'false' } }));
    return `<button type="button" class="ui-button ui-button-block style-preset${busyClass}" data-theme-preset-id="${preset.id}"${busyAttributes} aria-pressed="false" aria-label="${label}" data-tooltip="${label}"><span class="style-preset-scene" aria-hidden="true">${renderThemePresetWallpaper(preset)}${THEME_PRESET_SCENE_MARKUP}<span class="style-preset-check">${check.html}</span></span><span class="style-preset-name">${securityApi.escapeHtml(name)}</span></button>`;
};

const renderStyleSubgroup = (): string => {
    const presetsLabel = i18n.t('settings.style.presets.label');
    const presets = renderThemeOptionCarousel({ id: UI_IDS.THEME_PRESET_OPTIONS, label: presetsLabel, options: THEME_PRESETS.map(renderThemePreset).join('') });
    return renderSettingsSubgroup({
        title: i18n.t('settings.style.subgroupTitle'),
        description: i18n.t('settings.style.subgroupDescription'),
        content: renderSettingsGroup([renderSettingItem({ label: presetsLabel, help: i18n.t('settings.style.presets.help'), className: 'style-presets-item full-width', control: '', footer: presets })])
    });
};

export { renderStyleSubgroup };
