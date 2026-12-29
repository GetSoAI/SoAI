/* SoAI - Studio composer size, count and scale fields [frontend/assets/ts/pages/studio/rendering/composerSizeFieldsWidget.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { i18n } from '@core/i18n/index.ts';
import type { TrustedHtml } from '@core/security/public.ts';
import { EMPTY_UI_HTML, joinUiHtml, uiAttr, uiAttributes, uiHtml } from '@core/security/uiHtml.ts';
import { renderChoiceChips } from '@core/ui/controls/choicechips/view.ts';
import { STUDIO_ACTIONS } from '@pages/studio/actions.ts';
import type { StudioSizeSpec } from '@pages/studio/contracts/catalogDomain.ts';
import { sizingFor, type StudioSessionState } from '@pages/studio/contracts/sessionDomain.ts';
import { COUNT_SLIDER_MAX_POSITION, sliderPositionForCount } from '@pages/studio/mappers/countSliderScaleDomain.ts';
import { aspectRatio, formatDimensions, formatMegapixels, roundsTo, sizeChoices, validDimensions, type StudioDimensions } from '@pages/studio/mappers/geometryDomain.ts';
import { formGroup, iconButton, optionGroup, readonlyValue, roundButton, select } from '@pages/studio/rendering/studioMarkupDomain.ts';
import { currentOperationSize, currentSize, factorTarget, modelTitle, originalSize, outputPlan, outputUpscalerOptions, smallerOriginalTarget, selectedModel, selectedOperation, STUDIO_MAX_TOTAL_IMAGES, unmaskableSize, upscalePresets, upscaleReachFor, upscaleTarget } from '@pages/studio/state/selectorsDomain.ts';
import { countError, describeUnavailableSize, outputError, validateCustomSize } from '@pages/studio/state/validationDomain.ts';

const BUILT_IN_UPSCALER = 'builtin';
const GLYPH_BOX = 18;
const GLYPH_MINIMUM = 6;

const glyph = (width: number, height: number): TrustedHtml => {
    const scale = GLYPH_BOX / Math.max(width, height);
    return uiHtml`<span class="studio-size-option-glyph" style="${uiAttr(`--studio-glyph-w:${String(Math.max(GLYPH_MINIMUM, Math.round(width * scale)))}px;--studio-glyph-h:${String(Math.max(GLYPH_MINIMUM, Math.round(height * scale)))}px`)}" aria-hidden="true"></span>`;
};

const ratioText = (size: StudioDimensions): string => `(${aspectRatio(size.width, size.height)})`;

const outputSize = (state: StudioSessionState): StudioDimensions | null => {
    if (state.mode === 'upscale') return upscaleTarget(state);
    const choice = sizingFor(state.draft, state.mode).output;
    return choice.mode === 'original' ? originalSize(state) : choice.mode === 'custom' ? choice : (outputPlan(state)?.output ?? null);
};

const outputMaximum = (state: StudioSessionState): StudioDimensions | null => (state.mode === 'upscale' ? upscaleReachFor(state) : state.mode === 'edit' ? null : (outputPlan(state)?.maximum ?? null));

const dimensions = (size: StudioDimensions): string => formatDimensions(size.width, size.height);

const outputResolutionText = (state: StudioSessionState): { value: string; meta: string; caption: string } => {
    const size = outputSize(state);
    const original = state.mode === 'edit' && sizingFor(state.draft, state.mode).output.mode === 'original';
    const value = original ? i18n.t('studio.output.original') : validDimensions(size) ? dimensions(size) : '';
    const meta = validDimensions(size) ? (original ? dimensions(size) : ratioText(size)) : original ? i18n.t('studio.blocking.addEditImage') : '';
    if (state.mode !== 'edit') {
        const limit = outputMaximum(state);
        return { value, meta, caption: limit === null ? '' : i18n.t('studio.output.limit', { size: dimensions(limit) }) };
    }
    if (!validDimensions(size)) return { value, meta, caption: '' };
    const megapixels = i18n.t('studio.output.megapixels', { value: formatMegapixels(size.width * size.height, { maximumSignificantDigits: 2 }) });
    const metadata = [aspectRatio(size.width, size.height), megapixels];
    return { value, meta, caption: (original ? [value, ...metadata] : metadata).join(' - ') };
};

const outputHelp = (state: StudioSessionState): string => {
    const plan = outputPlan(state);
    if (plan === null || plan.kind === 'native' || outputError(state) !== null) return '';
    const values = { native: dimensions(plan.native), output: dimensions(plan.output) };
    if (plan.kind === 'downscale') return i18n.t('studio.output.helpDownscale', values);
    if (plan.kind === 'builtin') return plan.chain === null ? i18n.t('studio.output.helpBuiltIn', values) : '';
    return i18n.t('studio.output.helpUpscaler', { ...values, model: modelTitle(state, sizingFor(state.draft, state.mode).upscalerId) });
};

const outputWarning = (state: StudioSessionState): string | null => {
    const plan = outputPlan(state);
    if (plan?.chain == null || outputError(state) !== null) return null;
    return i18n.t('studio.output.warningChained', { limit: dimensions(plan.builtInMaximum), native: dimensions(plan.native), output: dimensions(plan.output), model: plan.chain.display.title });
};

const renderOutputWarning = (state: StudioSessionState): TrustedHtml => {
    const warning = outputWarning(state);
    return warning === null ? EMPTY_UI_HTML : uiHtml`<div class="form-disclaimer form-disclaimer-warning studio-inline-notice" role="status" data-presence data-presence-atomic>${warning}</div>`;
};

const sizeHelp = (state: StudioSessionState): string => {
    const plan = outputPlan(state);
    const execution = state.mode === 'edit' ? currentSize(state) : null;
    const executionNote = execution === null ? '' : i18n.t('studio.output.executionSize', { size: dimensions(execution) });
    const delivered = plan?.chain != null || plan?.kind === 'upscaler' ? plan.interim : plan?.output;
    const cropped = state.mode === 'edit' && plan !== null && delivered !== undefined && validDimensions(delivered) && !roundsTo(plan.native, delivered) && !roundsTo(plan.editReference, delivered);
    return [executionNote, cropped && outputError(state) === null ? i18n.t('studio.output.centerCrop') : '', outputHelp(state)].filter(Boolean).join(' · ');
};

const outputChoiceValue = (state: StudioSessionState): string => sizingFor(state.draft, state.mode).output.mode;

const renderOutputInputs = (state: StudioSessionState): TrustedHtml => {
    const size = outputSize(state);
    const maximum = outputMaximum(state);
    if (size === null) return EMPTY_UI_HTML;
    const invalid = outputError(state) === null ? null : 'true';
    const input = (side: 'width' | 'height', id: string, label: string, value: number, limit: number | null): TrustedHtml => uiHtml`<div><label for="${id}">${label}</label><input id="${id}" class="form-input" type="number" inputmode="numeric" data-output="${side}" value="${String(value)}" min="1" ${uiAttributes({ max: limit === null ? null : String(limit), 'aria-invalid': invalid })} aria-describedby="studio-output-caption studio-output-error"></div>`;
    return uiHtml`<div class="studio-custom-size studio-output-size" data-presence data-presence-atomic>${input('width', 'studio-output-w', i18n.t('studio.size.width'), size.width, maximum?.width ?? null)}<span class="studio-output-link" aria-hidden="true">×</span>${input('height', 'studio-output-h', i18n.t('studio.size.height'), size.height, maximum?.height ?? null)}</div>`;
};

const customOutputAvailability = (state: StudioSessionState): { disabled: boolean; tooltip?: string } => {
    const plan = outputPlan(state);
    const smaller = plan === null ? null : smallerOriginalTarget(state, plan);
    return { disabled: currentSize(state) === null && outputChoiceValue(state) !== 'custom', ...(smaller === null ? {} : { tooltip: i18n.t('studio.output.limit', { size: dimensions(smaller) }) }) };
};

const renderOutputEditor = (state: StudioSessionState): TrustedHtml => {
    const error = outputError(state);
    const upscaling = state.mode === 'upscale';
    const choices = [{ value: 'native', ariaLabel: i18n.t('studio.output.native'), content: uiHtml`${i18n.t('studio.output.native')}` }, ...(state.mode === 'edit' ? [{ value: 'original', ariaLabel: i18n.t('studio.output.originalAria'), tooltip: i18n.t('studio.output.originalTooltip'), content: uiHtml`${i18n.t('studio.output.original')}` }] : []), { value: 'custom', ariaLabel: i18n.t('studio.output.custom'), content: uiHtml`${i18n.t('studio.output.custom')}`, ...customOutputAvailability(state) }];
    const chips = upscaling ? EMPTY_UI_HTML : renderChoiceChips({ labelledBy: 'studio-output-label', action: STUDIO_ACTIONS.outputChoice, choices, selectedValue: outputChoiceValue(state), groupClassName: 'studio-choice-group studio-choice-group--count', chipClassName: 'studio-output-option' });
    const inputs = upscaling || sizingFor(state.draft, state.mode).output.mode === 'custom' ? renderOutputInputs(state) : EMPTY_UI_HTML;
    const caption = outputResolutionText(state).caption;
    return uiHtml`<div class="studio-subfield studio-output-editor" id="studio-output-editor" data-presence data-presence-atomic>
        <span class="form-help studio-output-editor-label" id="studio-output-label">${i18n.t('studio.output.label')}</span>
        ${chips}
        <div class="studio-disclosure-host" data-studio-ref="output-custom-host">${inputs}</div>
        <div class="form-help" data-studio-ref="output-limit" data-presence data-presence-atomic id="studio-output-caption" ${uiAttributes({ hidden: caption === '' })}>${caption}</div>
        <div class="form-field-error" id="studio-output-error" data-studio-ref="output-error" data-presence data-presence-atomic ${uiAttributes({ hidden: error === null })}>${error ?? ''}</div>
    </div>`;
};

const upscalerSelectOptions = (state: StudioSessionState): TrustedHtml => {
    const selected = sizingFor(state.draft, state.mode).upscalerId;
    const options = outputUpscalerOptions(state).map((option) => ({ builtIn: option.model.builtIn, value: option.model.id, selected: option.model.id === selected, disabled: !option.reachable && option.model.id !== selected, label: option.reach === null ? i18n.t('studio.upscaler.optionUnavailable', { model: option.model.display.title }) : i18n.t('studio.upscaler.option', { model: option.model.display.title, size: dimensions(option.reach) }) }));
    const entry = ({ builtIn: _builtIn, ...option }: (typeof options)[number]) => option;
    const builtIns = [{ value: BUILT_IN_UPSCALER, label: i18n.t('studio.upscaler.builtIn'), selected: selected === null }, ...options.filter((option) => option.builtIn).map(entry)];
    if (selected !== null && !options.some((option) => option.value === selected)) builtIns.push({ value: selected, label: i18n.t('studio.upscaler.optionUnavailable', { model: modelTitle(state, selected) }), selected: true });
    const models = options.filter((option) => !option.builtIn).map(entry);
    return joinUiHtml([optionGroup(i18n.t('studio.upscaler.builtInGroup'), builtIns), ...(models.length > 0 ? [optionGroup(i18n.t('studio.upscaler.modelsGroup'), models)] : [])]);
};

const wantsUpscaler = (state: StudioSessionState): boolean => {
    const kind = outputPlan(state)?.kind;
    return kind === 'builtin' || kind === 'upscaler';
};

const renderUpscalerPicker = (state: StudioSessionState): TrustedHtml => uiHtml`<div class="studio-subfield studio-upscaler-picker" data-presence data-presence-atomic><label for="studio-upscaler">${i18n.t('studio.upscaler.label')}</label>${select('studio-upscaler', upscalerSelectOptions(state), false, 'studio-upscaler-help')}<div class="form-help" id="studio-upscaler-help">${i18n.t('studio.upscaler.help')}</div></div>`;

const renderOutputValue = (size: StudioDimensions | null, text: ReturnType<typeof outputResolutionText>): TrustedHtml => uiHtml`<span class="studio-output-value" data-studio-ref="output-value">${validDimensions(size) ? glyph(size.width, size.height) : EMPTY_UI_HTML}<span class="studio-output-dims" dir="auto">${text.value}</span>${text.meta === '' ? EMPTY_UI_HTML : uiHtml` <span class="studio-readonly-value-meta" dir="auto">${text.meta}</span>`}</span>`;

const renderOutputResolution = (state: StudioSessionState): TrustedHtml => {
    const size = outputSize(state);
    if (size === null && state.mode !== 'edit') return EMPTY_UI_HTML;
    const text = outputResolutionText(state);
    const open = state.draft.outputOpen;
    const label = open ? i18n.t('studio.output.closeEditor') : i18n.t('studio.output.openEditor');
    const trailing = roundButton('edit', 'edit', label, STUDIO_ACTIONS.editResolution, { className: 'studio-output-edit', attributes: uiHtml`aria-expanded="${String(open)}" aria-controls="studio-output-editor" data-studio-ref="output-toggle"` });
    const resolution = uiHtml`<div class="studio-output-resolution studio-readonly-value" data-presence data-presence-atomic>${renderOutputValue(size, text)}${trailing}</div>`;
    const picker = state.mode !== 'upscale' && wantsUpscaler(state) ? renderUpscalerPicker(state) : EMPTY_UI_HTML;
    return uiHtml`${resolution}<div class="studio-disclosure-host" data-studio-ref="output-host">${open ? renderOutputEditor(state) : EMPTY_UI_HTML}</div><div class="studio-disclosure-host" data-studio-ref="upscaler-host">${picker}</div><div class="studio-disclosure-host" data-studio-ref="output-warning-host">${state.mode === 'upscale' ? EMPTY_UI_HTML : renderOutputWarning(state)}</div>`;
};

const renderCustomSize = (state: StudioSessionState, size: Extract<StudioSizeSpec, { type: 'grid' }>): TrustedHtml => {
    const error = validateCustomSize(state);
    const invalid = error === null ? null : 'true';
    return uiHtml`<div class="studio-subfield" data-presence data-presence-atomic>
        <div class="studio-custom-size">
            <div><label for="studio-custom-w">${i18n.t('studio.size.width')}</label><input id="studio-custom-w" class="form-input" type="number" inputmode="numeric" data-custom="width" value="${String(sizingFor(state.draft, state.mode).custom.width)}" min="${String(size.minimum.width)}" max="${String(size.maximum.width)}" step="${String(size.alignment.width)}" aria-describedby="studio-custom-error" ${uiAttributes({ 'aria-invalid': invalid })}></div>
            ${iconButton('replace', i18n.t('studio.size.swap'), STUDIO_ACTIONS.swapSize)}
            <div><label for="studio-custom-h">${i18n.t('studio.size.height')}</label><input id="studio-custom-h" class="form-input" type="number" inputmode="numeric" data-custom="height" value="${String(sizingFor(state.draft, state.mode).custom.height)}" min="${String(size.minimum.height)}" max="${String(size.maximum.height)}" step="${String(size.alignment.height)}" aria-describedby="studio-custom-error" ${uiAttributes({ 'aria-invalid': invalid })}></div>
        </div>
        <div class="form-help">${i18n.t('studio.size.customHelp', { minimum: size.minimum.width, maximum: size.maximum.width, step: size.alignment.width, megapixels: formatMegapixels(size.maximumPixels) })}</div>
        <div class="form-field-error" id="studio-custom-error" data-studio-ref="custom-error" data-presence data-presence-atomic ${uiAttributes({ hidden: error === null })}>${error ?? ''}</div>
    </div>`;
};

const sizeFieldError = (state: StudioSessionState): string | null => {
    const model = selectedModel(state);
    const size = currentOperationSize(state);
    if (model === null || size === null || unmaskableSize(state) !== null) return null;
    if ((size.type === 'fixed' && sizeChoices(size).length === 0) || (state.mode === 'edit' && sizingFor(state.draft, state.mode).sizeKey === null && currentSize(state) === null)) return i18n.t('studio.size.noPoolSizeError');
    if (size.type === 'fixed' && sizeChoices(size).length === 1 && currentSize(state) !== null) return null;
    return currentSize(state) === null ? i18n.t('studio.size.unavailable', { size: describeUnavailableSize(state) }) : null;
};

const renderSizeField = (state: StudioSessionState): TrustedHtml => {
    const model = selectedModel(state);
    const size = currentOperationSize(state);
    if (model === null || size === null) return formGroup('size', { label: i18n.t('studio.size.label'), body: readonlyValue(i18n.t('studio.size.chooseModel')) });
    const choices = sizeChoices(size);
    const error = sizeFieldError(state) ?? '';
    if (size.type === 'fixed' && choices.length === 0) return formGroup('size', { label: i18n.t('studio.size.label'), body: readonlyValue(i18n.t('studio.size.noPoolSize')), error });
    const single = size.type === 'fixed' && choices.length === 1 && currentSize(state) !== null;
    const sizeKey = sizingFor(state.draft, state.mode).sizeKey;
    const selected = state.mode === 'edit' && sizeKey === null ? 'automatic' : sizeKey === 'custom' && size.type === 'grid' ? 'custom' : (currentSize(state)?.key ?? null);
    const resolution = renderOutputResolution(state);
    if (single) {
        const note = model.type === 'pool' ? i18n.t('studio.size.onlyPool', { model: model.display.title }) : i18n.t('studio.size.onlyModel', { model: model.display.title });
        return formGroup('size', { label: i18n.t('studio.size.label'), body: resolution, help: [sizeHelp(state) || note].join(' ') });
    }
    const chips = choices.map((choice) => {
        const size = formatDimensions(choice.width, choice.height);
        const repeatedLabel = choices.some((other) => other !== choice && other.label === choice.label);
        return { value: choice.key, ariaLabel: `${choice.label}, ${size}`, tooltip: `${size} · ${aspectRatio(choice.width, choice.height)}`, content: uiHtml`${glyph(choice.width, choice.height)}<span class="studio-size-option-label">${repeatedLabel ? size : choice.label}</span>` };
    });
    if (state.mode === 'edit') chips.unshift({ value: 'automatic', ariaLabel: i18n.t('studio.output.automaticSize'), tooltip: i18n.t('studio.output.automaticSize'), content: uiHtml`<span class="studio-size-option-label">${i18n.t('studio.output.automaticSize')}</span>` });
    if (size.type === 'grid') chips.push({ value: 'custom', ariaLabel: i18n.t('studio.size.customLabel'), tooltip: i18n.t('studio.size.customTooltip', { minimum: size.minimum.width, maximum: size.maximum.width }), content: uiHtml`<span class="studio-size-option-glyph studio-size-option-glyph--custom" aria-hidden="true"></span><span class="studio-size-option-label">${i18n.t('studio.size.custom')}</span>` });
    const custom = selected === 'custom' && size.type === 'grid' ? renderCustomSize(state, size) : EMPTY_UI_HTML;
    const body = uiHtml`${renderChoiceChips({ labelledBy: 'studio-size-label', action: STUDIO_ACTIONS.sizeChoice, choices: chips, selectedValue: selected, groupClassName: 'studio-choice-group studio-choice-group--sizes', chipClassName: 'studio-size-option' })}<div class="studio-disclosure-host" data-studio-ref="custom-host">${custom}</div>${resolution}`;
    return formGroup('size', { label: i18n.t('studio.size.label'), labelId: 'studio-size-label', body, help: sizeHelp(state), error });
};

const renderCountCustom = (state: StudioSessionState): TrustedHtml => {
    const error = countError(state);
    const { count } = state.draft;
    const bounds = uiAttributes({ min: '1', max: String(STUDIO_MAX_TOTAL_IMAGES), step: '1' });
    const value = Number.isFinite(count) ? String(count) : '';
    const sliderCount = error === null ? count : 1;
    return uiHtml`<div class="studio-subfield studio-count-custom" data-presence data-presence-atomic>
        <label id="studio-count-custom-label" for="studio-count-custom">${i18n.t('studio.count.customLabel')}</label>
        <input id="studio-count-range" class="ui-range" type="range" min="0" max="${String(COUNT_SLIDER_MAX_POSITION)}" step="1" value="${String(sliderPositionForCount(sliderCount))}" aria-valuetext="${i18n.formatNumber(sliderCount)}" aria-labelledby="studio-count-custom-label">
        <input id="studio-count-custom" class="form-input" type="number" inputmode="numeric" ${bounds} value="${value}" aria-invalid="${String(error !== null)}" aria-describedby="studio-count-custom-help studio-count-custom-error">
        <div class="form-help" id="studio-count-custom-help">${i18n.t('studio.count.customHelp')}</div>
        <div class="form-field-error" id="studio-count-custom-error" data-studio-ref="count-custom-error" data-presence data-presence-atomic ${uiAttributes({ hidden: error === null })}>${error ?? ''}</div>
    </div>`;
};

const countChoices = (state: StudioSessionState, presetCount: number) => {
    const { count, countCustom } = state.draft;
    const choices = Array.from({ length: presetCount }, (_slot, index) => ({ value: String(index + 1), ariaLabel: i18n.plural('studio.count.option', index + 1), content: uiHtml`${i18n.formatNumber(index + 1)}` }));
    choices.push({ value: 'custom', ariaLabel: i18n.t('studio.count.customAria'), content: uiHtml`${i18n.t('studio.count.custom')}` });
    const selectedValue = countCustom || count > presetCount ? 'custom' : String(count);
    return { choices, selectedValue, action: STUDIO_ACTIONS.countChoice, chipClassName: 'studio-count-option ui-choice-chip--neutral' };
};

const renderCountField = (state: StudioSessionState): TrustedHtml => {
    if (selectedOperation(state) === null) return formGroup('count', { label: i18n.t('studio.count.label'), body: readonlyValue(i18n.t('studio.size.chooseModel')) });
    const body = uiHtml`${renderChoiceChips({ ...countChoices(state, 1), labelledBy: 'studio-count-label', groupClassName: 'studio-choice-group studio-choice-group--count studio-image-count-choices' })}<div class="studio-disclosure-host" data-studio-ref="count-custom-host">${state.draft.countCustom ? renderCountCustom(state) : EMPTY_UI_HTML}</div>`;
    return formGroup('count', { label: i18n.t('studio.count.label'), labelId: 'studio-count-label', body });
};

const selectedFactor = (state: StudioSessionState): string | null => {
    const { factor, target } = state.draft.upscale;
    if (factor === null) return null;
    if (target === null) return String(factor);
    const preset = factorTarget(state, factor);
    return preset !== null && preset.width === target.width && preset.height === target.height ? String(factor) : null;
};

const renderFactorField = (state: StudioSessionState): TrustedHtml => {
    const operation = selectedOperation(state);
    const factors = upscalePresets(selectedModel(state));
    const picker = renderChoiceChips({ labelledBy: 'studio-factor-label', action: STUDIO_ACTIONS.factorChoice, choices: factors.map((value) => ({ value: String(value), ariaLabel: `×${String(value)}`, ...(factors.length === 1 ? { tooltip: i18n.t('studio.factor.only') } : {}), content: uiHtml`×${String(value)}` })), selectedValue: selectedFactor(state), groupClassName: 'studio-choice-group studio-choice-group--count', chipClassName: 'studio-count-option' });
    const help = `${operation?.upscale?.preserveAspectRatio ? i18n.t('studio.factor.helpAspect') : i18n.t('studio.factor.help')} · ${i18n.t('studio.output.upscaleHelp')}`;
    return formGroup('factor', { label: i18n.t('studio.factor.label'), labelId: 'studio-factor-label', body: uiHtml`${picker}${renderOutputResolution(state)}`, help });
};

export { customOutputAvailability, BUILT_IN_UPSCALER, glyph, countChoices, outputMaximum, outputSize, outputWarning, outputResolutionText, renderOutputValue, renderOutputWarning, renderCountCustom, renderCountField, renderCustomSize, renderFactorField, renderOutputEditor, renderOutputInputs, renderSizeField, renderUpscalerPicker, sizeFieldError, sizeHelp, wantsUpscaler };
