/* SoAI - Studio composer advanced settings [frontend/assets/ts/pages/studio/rendering/composerAdvancedFieldWidget.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { insertWithPresence, isPresenceExiting, removeWithPresence } from '@core/animations/presence/public.ts';
import { reconcileChildNodes } from '@core/dom/childNodeReconciliation.ts';
import { patchOrderedChildren } from '@core/dom/orderedChildPatching.ts';
import { replaceChildrenIfChanged, syncElementShell } from '@core/dom/patching.ts';
import { STUDIO_MAX_NOISE_PERCENT } from '@core/studio/noise.ts';
import { requireStudioChild } from '@pages/studio/dom.ts';
import type { StudioSeedMode } from '@core/studio/seedModes.ts';
import { i18n } from '@core/i18n/index.ts';
import { renderLabelAttributes, type TrustedHtml } from '@core/security/public.ts';
import { EMPTY_UI_HTML, uiAttr, uiAttributes, uiHtml } from '@core/security/uiHtml.ts';
import { STUDIO_ACTIONS } from '@pages/studio/actions.ts';
import { TUNABLE_ROLES } from '@pages/studio/contracts/catalogDomain.ts';
import type { StudioSessionState } from '@pages/studio/contracts/sessionDomain.ts';
import { button, icon, iconSlot, select, selectOptions } from '@pages/studio/rendering/studioMarkupDomain.ts';
import { changedSettings, isNoiseLocked, parameterValue, seedModes, seedTakesValue, selectedOperation, tunableParameterSpec } from '@pages/studio/state/selectorsDomain.ts';
import { parameterInvalid, validateSeed } from '@pages/studio/state/validationDomain.ts';

const roleSummary = (role: string): string => {
    switch (role) {
        case 'num_inference_steps':
            return i18n.t('studio.advanced.steps');
        case 'guidance_scale':
            return i18n.t('studio.advanced.guidance');
        case 'strength':
            return i18n.t('studio.advanced.strength');
        case 'noise_percent':
            return i18n.t('studio.advanced.noise');
        case 'negative_prompt':
            return i18n.t('studio.advanced.negative');
        default:
            return i18n.t('studio.advanced.seed');
    }
};

const seedLabel = (mode: StudioSeedMode): string => (mode === 'default' ? i18n.t('studio.seed.modeDefault') : mode === 'fixed' ? i18n.t('studio.seed.modeFixed') : mode === 'increment' ? i18n.t('studio.seed.modeIncrement') : i18n.t('studio.seed.modeRandom'));

const seedHelp = (mode: StudioSeedMode): string => (mode === 'default' ? i18n.t('studio.seed.helpDefault') : mode === 'fixed' ? i18n.t('studio.seed.helpFixed') : mode === 'increment' ? i18n.t('studio.seed.helpIncrement') : i18n.t('studio.seed.helpRandom'));

const formatParameter = (value: number | string | null): string => (typeof value === 'number' ? i18n.formatNumber(value, { maximumFractionDigits: 4, useGrouping: false }) : (value ?? ''));

const settingLabel = (controlId: string, role: string, label: string, changed: ReadonlySet<string>, value: TrustedHtml = EMPTY_UI_HTML): TrustedHtml => uiHtml`<span class="studio-param-label"><label for="${uiAttr(controlId)}">${label}${value}</label><span class="studio-changed-dot" data-changed-setting="${uiAttr(role)}" data-presence role="img" aria-label="${uiAttr(i18n.t('studio.advanced.changed'))}" ${uiAttributes({ hidden: !changed.has(role) })}></span></span>`;

const numberField = (state: StudioSessionState, role: string, label: string, changed: ReadonlySet<string>): TrustedHtml => {
    const spec = tunableParameterSpec(state, role);
    if (spec === null) return EMPTY_UI_HTML;
    const value = parameterValue(state, role);
    const range = spec.minimum !== null && spec.maximum !== null ? `${formatParameter(spec.minimum)}–${formatParameter(spec.maximum)}` : '';
    const help = spec.hasDefault ? i18n.t('studio.advanced.defaultRange', { value: formatParameter(spec.defaultValue), range }) : range;
    return uiHtml`<div class="studio-param">${settingLabel(`studio-param-${role}`, role, label, changed)}<input id="studio-param-${uiAttr(role)}" class="form-input" type="number" data-parameter="${uiAttr(role)}" ${uiAttributes({ min: spec.minimum, max: spec.maximum, step: spec.type === 'float' ? 'any' : 1, placeholder: spec.hasDefault ? null : i18n.t('studio.advanced.perModel') })} value="${value === null ? '' : String(value)}" aria-invalid="${String(parameterInvalid(state, role, value))}"><div class="form-help">${help}</div></div>`;
};

const renderSeedInput = (state: StudioSessionState): TrustedHtml => {
    const error = validateSeed(state);
    return uiHtml`<div data-presence data-presence-atomic><label for="studio-seed">${i18n.t('studio.seed.valueLabel')}</label><input id="studio-seed" class="form-input" type="text" inputmode="numeric" autocomplete="off" spellcheck="false" value="${uiAttr(state.draft.seed)}" placeholder="421337" aria-describedby="studio-seed-error" ${uiAttributes({ 'aria-invalid': error === null ? null : 'true' })}><div class="form-field-error" id="studio-seed-error" data-studio-ref="seed-error" data-presence data-presence-atomic ${uiAttributes({ hidden: error === null })}>${error ?? ''}</div></div>`;
};

const resetButton = (): TrustedHtml => uiHtml`<span data-presence data-presence-atomic>${button(i18n.t('studio.advanced.reset'), { action: STUDIO_ACTIONS.resetAdvanced, small: true, icon: 'refresh', tooltip: i18n.t('studio.advanced.resetTooltip') })}</span>`;

const formatNoisePercent = (value: number): string => i18n.formatNumber(value / STUDIO_MAX_NOISE_PERCENT, { style: 'percent', maximumFractionDigits: 0 });

const renderNoiseField = (state: StudioSessionState, changed: ReadonlySet<string>): TrustedHtml => {
    const masked = isNoiseLocked(state);
    const value = masked ? 0 : state.draft.noisePercent;
    const formatted = formatNoisePercent(value);
    return uiHtml`<div class="studio-param" data-advanced-part="noise">
        ${settingLabel('studio-noise', 'noise_percent', i18n.t('studio.advanced.noise'), changed, uiHtml` <span data-studio-ref="noise-value" aria-hidden="true">${formatted}</span>`)}
        <input id="studio-noise" class="ui-range" type="range" min="0" max="${String(STUDIO_MAX_NOISE_PERCENT)}" step="1" value="${String(value)}" aria-valuetext="${uiAttr(formatted)}" aria-describedby="studio-noise-help" ${uiAttributes({ disabled: masked })}>
        <div class="form-help" id="studio-noise-help">${masked ? i18n.t('studio.advanced.noiseMasked') : i18n.t('studio.advanced.noiseHelp')}</div>
    </div>`;
};

const patchNoiseField = (current: HTMLElement, incoming: HTMLElement): boolean => {
    const currentInput = requireStudioChild(current, '#studio-noise', HTMLInputElement);
    const nextInput = requireStudioChild(incoming, '#studio-noise', HTMLInputElement);
    const valueChanged = currentInput.value !== nextInput.value;
    if (valueChanged) currentInput.value = nextInput.value;
    return reconcileChildNodes(current, Array.from(incoming.childNodes)) || valueChanged;
};

const patchRetainedAdvancedNoise = (current: HTMLElement, incoming: HTMLElement): void => {
    const selector = '[data-advanced-part="noise"]';
    patchNoiseField(requireStudioChild(current, selector, HTMLElement), requireStudioChild(incoming, selector, HTMLElement));
};

const patchAdvancedField = (current: Element, incoming: Element): boolean =>
    reconcileChildNodes(current, Array.from(incoming.childNodes), {
        preservedAttributeNames: new Set(['data-presence-state', 'data-presence-visual-only', 'style', 'inert']),
        patchChildren: (target, source) => {
            if (target.id === 'studio-advanced' && source.firstChild === null) {
                const body = target.firstElementChild;
                if (body !== null && isPresenceExiting(body)) return false;
            }
            if (!(target instanceof HTMLElement) || !(source instanceof HTMLElement) || !target.classList.contains('studio-advanced-body') || !source.classList.contains('studio-advanced-body')) return null;
            return patchOrderedChildren({
                existingParent: target,
                createdParent: source,
                resolveChildKey: (child) => child.dataset['advancedPart'] ?? null,
                insertChild: (parent, child, anchor) => {
                    insertWithPresence(parent, child, anchor);
                    return child;
                },
                removeChild: removeWithPresence,
                isChildDetaching: isPresenceExiting,
                replaceUnsupportedChildren: () => replaceChildrenIfChanged(target, source),
                patchChild: (existing, next, key) => {
                    const shell = syncElementShell({ target: existing, source: next });
                    return (key === 'noise' ? patchNoiseField(existing, next) : replaceChildrenIfChanged(existing, next)) || shell;
                }
            });
        }
    });

const renderAdvancedBody = (state: StudioSessionState): TrustedHtml => {
    const operation = selectedOperation(state);
    if (operation === null) return EMPTY_UI_HTML;
    const modes = seedModes(state);
    const changed = changedSettings(state);
    const negative = operation.parameters.has('negative_prompt') ? uiHtml`<div data-advanced-part="negative">${settingLabel('studio-negative', 'negative_prompt', i18n.t('studio.advanced.negativeLabel'), changed)}<textarea id="studio-negative" class="form-input studio-negative-input" dir="auto" rows="2" placeholder="${uiAttr(i18n.t('studio.advanced.negativePlaceholder'))}">${state.draft.negative}</textarea></div>` : EMPTY_UI_HTML;
    const seed = modes.length ? uiHtml`<div class="studio-field-row studio-field-row--even" data-advanced-part="seed"><div>${settingLabel('studio-seed-mode', 'image_seed', i18n.t('studio.seed.label'), changed)}${select('studio-seed-mode', selectOptions(modes.map((mode) => ({ value: mode, label: seedLabel(mode), selected: state.draft.seedMode === mode }))))}</div><div data-studio-ref="seed-host">${seedTakesValue(state.draft.seedMode) ? renderSeedInput(state) : EMPTY_UI_HTML}</div></div><div class="form-help" data-advanced-part="seed-help" data-studio-ref="seed-help">${seedHelp(state.draft.seedMode)}</div>` : EMPTY_UI_HTML;
    return uiHtml`<div class="studio-subfield studio-advanced-body" data-presence data-presence-atomic>
        <div class="studio-field-row studio-field-row--even" data-advanced-part="model">${numberField(state, 'num_inference_steps', i18n.t('studio.advanced.stepsLabel'), changed)}${numberField(state, 'guidance_scale', i18n.t('studio.advanced.guidanceLabel'), changed)}${numberField(state, 'strength', i18n.t('studio.advanced.strengthLabel'), changed)}</div>
        ${negative}${renderNoiseField(state, changed)}${seed}
        <div class="studio-advanced-footer" data-advanced-part="footer"><span class="form-help">${i18n.t('studio.advanced.savedInModels')}</span><span class="studio-advanced-reset-host" data-studio-ref="reset-host">${changed.size > 0 ? resetButton() : EMPTY_UI_HTML}</span></div>
    </div>`;
};

const renderAdvancedField = (state: StudioSessionState): TrustedHtml => {
    const operation = selectedOperation(state);
    const changed = changedSettings(state).size;
    if (operation === null) return uiHtml`<div data-field="advanced"></div>`;
    const roles = TUNABLE_ROLES.filter((role) => tunableParameterSpec(state, role) !== null);
    if (operation.parameters.has('negative_prompt')) roles.push('negative_prompt');
    roles.push('noise_percent');
    if (seedModes(state).length > 0) roles.push('image_seed');
    const summary = roles.map(roleSummary).join(', ');
    const label = i18n.t('studio.advanced.label');
    return uiHtml`<div class="form-group" data-field="advanced">
        <button type="button" class="ui-button ui-variant-ghost studio-advanced-toggle" data-action="${STUDIO_ACTIONS.toggleAdvanced}" aria-expanded="${String(state.advancedOpen)}" aria-controls="studio-advanced" ${renderLabelAttributes({ ariaLabel: label, tooltip: summary })}>${iconSlot('model-config')}<span>${label}</span><span class="ui-status-badge status-green" data-studio-ref="advanced-count" data-presence ${uiAttributes({ hidden: changed === 0 })}>${i18n.plural('studio.advanced.changedCount', changed)}</span><span class="ui-icon studio-advanced-chevron" aria-hidden="true">${icon('chevron-down')}</span></button>
        <div class="studio-disclosure-host" id="studio-advanced" data-studio-ref="advanced-host">${state.advancedOpen ? renderAdvancedBody(state) : EMPTY_UI_HTML}</div>
    </div>`;
};

export { formatNoisePercent, patchAdvancedField, patchRetainedAdvancedNoise, renderAdvancedBody, renderAdvancedField, renderSeedInput, resetButton, seedHelp };
