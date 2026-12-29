/* SoAI - Settings page theme manager events [frontend/assets/ts/pages/settings/controllers/thememanager/events.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { getAuthManager } from '@core/auth/public.ts';
import { getAccessibleLandingPages, resolveDefaultAuthenticatedRoute } from '@core/routing/router/authRouteTarget.ts';
import { setSelectValueAndSyncDefault } from '@core/dom/selectSelection.ts';
import { narrowInput, narrowSelect } from '@core/dom/narrowElement.ts';
import { getDocumentElement, getEventHub } from '@core/environment/public.ts';
import { normalizeAccentColorPreference, readDefaultAccentColor } from '@core/theme/accentColor.ts';
import { normalizeSurfaceColorPreference } from '@core/theme/surfaceColor.ts';
import { setControlDisabledState } from '@core/ui/controls/disabledState.ts';
import { readEffectToggles } from '@pages/settings/controllers/thememanager/effectsWidget.ts';
import { UI_IDS } from '@features/settings/public.ts';
import type { UiPreferenceKey } from '@core/settings/settingsFieldKeys.ts';
import { ThemeColorPreferenceController } from '@pages/settings/controllers/thememanager/ThemeColorPreferenceController.ts';
import { SURFACE_COLOR_PICKER_FALLBACK } from '@pages/settings/controllers/thememanager/themeColorControlsWidget.ts';
import type { AddThemeManagerCleanup, ThemeManagerHost } from '@pages/settings/controllers/thememanager/contracts.ts';
import { bindSimpleToggleControls, setupChartsEventListeners } from '@pages/settings/controllers/thememanager/effects.ts';

interface ThemeEventsControllerDependencies {
    host: ThemeManagerHost;
    getGrantedActions: () => ReadonlySet<string>;
    addCleanup: AddThemeManagerCleanup;
    updatePreferenceToggleLabel: (element: Element, enabled?: boolean) => void;
}

class ThemeEventsController {
    readonly #getGrantedActions: () => ReadonlySet<string>;
    readonly #host: ThemeManagerHost;
    readonly #projections: Array<() => void> = [];
    readonly #addCleanup: AddThemeManagerCleanup;
    readonly #updatePreferenceToggleLabel: (element: Element, enabled?: boolean) => void;

    constructor({ host, getGrantedActions, addCleanup, updatePreferenceToggleLabel }: ThemeEventsControllerDependencies) {
        this.#host = host;
        this.#getGrantedActions = getGrantedActions;
        this.#addCleanup = addCleanup;
        this.#updatePreferenceToggleLabel = updatePreferenceToggleLabel;
    }

    setupEventListeners(): void {
        this.dispose();
        this.#setupThemeEventListeners();
        this.#setupEffectsEventListeners();
        bindSimpleToggleControls({
            host: this.#host,
            addPreferenceProjection: (project) => this.#projections.push(project),
            addCleanup: this.#addCleanup,
            updatePreferenceToggleLabel: this.#updatePreferenceToggleLabel
        });
        setupChartsEventListeners({
            host: this.#host,
            addPreferenceProjection: (project) => this.#projections.push(project),
            addCleanup: this.#addCleanup
        });
    }

    syncUiPreferences(): void {
        for (const project of this.#projections) project();
    }

    dispose(): void {
        this.#projections.length = 0;
    }

    #bindPreferenceValueChange(element: HTMLInputElement | HTMLSelectElement, key: UiPreferenceKey): void {
        this.#projections.push(() => {
            const value = this.#host.uiPrefs.get(key);
            if (value !== null && typeof value !== 'string') throw new TypeError(`uiPrefs.${key} must be a string or null`);
            const selection = key === 'defaultPage' ? resolveDefaultAuthenticatedRoute(value, getAccessibleLandingPages(getAuthManager(), this.#getGrantedActions())).id : (value ?? '');
            if (element instanceof HTMLSelectElement && element.value !== selection) setSelectValueAndSyncDefault(element, selection);
            else if (element.value !== selection) element.value = selection;
        });
        this.#addCleanup(
            this.#host.pageResources.on(element, 'change', () => {
                this.#host.uiPrefs.set(key, element.value);
            })
        );
    }

    #setupThemeEventListeners(): void {
        const themeSelect = narrowSelect(this.#host.pageDom.requireHTMLElement('theme-select'), 'Theme select');
        const colorController = new ThemeColorPreferenceController(this.#host);
        const accentControl = colorController.requireControl(UI_IDS.ACCENT_COLOR_PICKER, UI_IDS.ACCENT_COLOR_CLEAR, {
            picker: 'Accent color picker',
            clearButton: 'Accent color clear button'
        });
        const surfaceControl = colorController.requireControl(UI_IDS.SURFACE_COLOR_PICKER, UI_IDS.SURFACE_COLOR_CLEAR, {
            picker: 'Surface color picker',
            clearButton: 'Surface color clear button'
        });

        const readThemeDefaultAccent = (): string => readDefaultAccentColor(getDocumentElement());
        const readSurfaceDefault = (): string => {
            const normalized = normalizeSurfaceColorPreference(SURFACE_COLOR_PICKER_FALLBACK);
            if (!normalized) {
                throw new Error('Theme default surface color must be a valid hex color');
            }
            return normalized;
        };

        const syncColors = (): void => {
            const defaultAccent = readThemeDefaultAccent();
            const accent = normalizeAccentColorPreference(this.#host.uiPrefs.get('accentColor'));
            colorController.setNullableColor(accentControl, accent === defaultAccent ? null : accent, defaultAccent);
            colorController.setNullableColor(surfaceControl, normalizeSurfaceColorPreference(this.#host.uiPrefs.get('surfaceColor')), readSurfaceDefault());
        };
        this.#projections.push(syncColors);
        syncColors();
        this.#bindPreferenceValueChange(themeSelect, 'theme');
        const syncAccentPickerToThemeDefault = (): void => {
            const accent = normalizeAccentColorPreference(this.#host.uiPrefs.get('accentColor'));
            if (accent === null || accent === readThemeDefaultAccent()) colorController.setNullableColor(accentControl, null, readThemeDefaultAccent());
        };

        this.#addCleanup(
            this.#host.pageResources.on(themeSelect, 'change', () => {
                syncAccentPickerToThemeDefault();
            })
        );
        this.#addCleanup(this.#host.pageResources.on(getEventHub(), 'themeChanged', syncAccentPickerToThemeDefault));

        this.#addCleanup(
            this.#host.pageResources.on(accentControl.picker, 'input', () => {
                const normalized = colorController.readRequiredColor(accentControl, normalizeAccentColorPreference, 'Accent color picker value must be a valid hex color');
                const nextValue = normalized === readThemeDefaultAccent() ? null : normalized;
                this.#host.uiPrefs.set('accentColor', nextValue);
                colorController.setNullableColor(accentControl, nextValue, readThemeDefaultAccent());
            })
        );

        this.#addCleanup(
            this.#host.pageResources.on(accentControl.clearButton, 'click', () => {
                this.#host.uiPrefs.set('accentColor', null);
                colorController.clearNullableColor(accentControl, readThemeDefaultAccent());
            })
        );

        this.#addCleanup(
            this.#host.pageResources.on(surfaceControl.picker, 'input', () => {
                const normalized = colorController.readRequiredColor(surfaceControl, normalizeSurfaceColorPreference, 'Surface color picker value must be a valid hex color');
                this.#host.uiPrefs.set('surfaceColor', normalized);
                colorController.setNullableColor(surfaceControl, normalized, readSurfaceDefault());
            })
        );

        this.#addCleanup(
            this.#host.pageResources.on(surfaceControl.clearButton, 'click', () => {
                this.#host.uiPrefs.set('surfaceColor', null);
                colorController.clearNullableColor(surfaceControl, readSurfaceDefault());
            })
        );
    }

    #setupEffectsEventListeners(): void {
        const disableAnimationsToggle = narrowInput(this.#host.pageDom.requireHTMLElement('disable-animations-toggle'), 'Disable animations toggle');
        const glass = narrowInput(this.#host.pageDom.requireHTMLElement('glass-effects-toggle'), 'Glass effects toggle');
        const transparency = narrowInput(this.#host.pageDom.requireHTMLElement('transparency-effects-toggle'), 'Transparency effects toggle');
        const animationOptionsPanel = this.#host.pageDom.requireHTMLElement('animation-options-panel');
        const projectEffects = (): void => {
            const effects = readEffectToggles(this.#host);
            disableAnimationsToggle.checked = effects.reduceMotions;
            transparency.checked = effects.transparencyEnabled;
            glass.checked = effects.glassEnabled;
            setControlDisabledState(glass, !transparency.checked);
            this.#updatePreferenceToggleLabel(disableAnimationsToggle, disableAnimationsToggle.checked);
            this.#updatePreferenceToggleLabel(transparency, transparency.checked);
            this.#updatePreferenceToggleLabel(glass, glass.checked);
            animationOptionsPanel.classList.toggle('u-hidden', disableAnimationsToggle.checked);
        };
        this.#projections.push(projectEffects);
        projectEffects();

        const toggleBindings: Array<[HTMLInputElement, UiPreferenceKey]> = [
            [disableAnimationsToggle, 'reduceMotions'],
            [transparency, 'transparencyEnabled'],
            [glass, 'glassEnabled']
        ];
        for (const [toggle, key] of toggleBindings) {
            this.#addCleanup(
                this.#host.pageResources.on(toggle, 'change', () => {
                    if (!toggle.disabled) this.#host.uiPrefs.set(key, toggle.checked);
                    projectEffects();
                })
            );
        }

        const animationSelectBindings: Array<[string, UiPreferenceKey]> = [
            ['page-animation-select', 'pageAnimation'],
            ['modal-animation-select', 'modalAnimation'],
            ['notification-animation-select', 'notificationAnimation'],
            ['animation-speed-select', 'animationSpeed'],
            ['interface-font-select', 'interfaceFont'],
            ['default-page-select', 'defaultPage']
        ];
        for (const [elementId, prefKey] of animationSelectBindings) {
            const select = narrowSelect(this.#host.pageDom.requireHTMLElement(elementId), `${prefKey} select`);
            this.#bindPreferenceValueChange(select, prefKey);
        }
    }
}

export { ThemeEventsController };
