/* SoAI - Studio results placeholder: loading, setup and empty states [frontend/assets/ts/pages/studio/rendering/placeholderWidget.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { operationTitle } from '@pages/studio/mappers/jobPresentationDomain.ts';
import { isResultGroupSuppressed } from '@pages/studio/mappers/batchDomain.ts';
import { stageBatchJobs } from '@pages/studio/state/stageBatchState.ts';
import { modelsFor, operationFor, unavailableModelsFor } from '@pages/studio/state/selectorsDomain.ts';
import { standaloneResults } from '@pages/studio/state/resultImagePlacementDomain.ts';
import { i18n } from '@core/i18n/index.ts';
import type { TrustedHtml } from '@core/security/public.ts';
import { EMPTY_UI_HTML, joinUiHtml, uiAttr, uiAttributes, uiHtml } from '@core/security/uiHtml.ts';
import { renderSuggestionCards } from '@core/ui/controls/suggestioncards/view.ts';
import type { IconName } from '@core/ui/icons/iconRegistry.generated.ts';
import { STUDIO_ACTIONS } from '@pages/studio/actions.ts';
import { STUDIO_MODES, type StudioMode, type StudioSessionState } from '@pages/studio/contracts/sessionDomain.ts';
import { unavailableModelText } from '@pages/studio/rendering/composerModelFieldWidget.ts';
import { button, icon, iconSlot } from '@pages/studio/rendering/studioMarkupDomain.ts';

type StudioSetupReason = 'error' | StudioMode;

const PLUGIN_REASONS: ReadonlySet<string> = new Set(['image_backend_unavailable', 'image_quantization_dependency', 'image_quantization_gpu', 'image_quantization_hardware_unavailable', 'image_quantization_memory', 'image_quantization_select_gpu']);

type StudioExampleId = 'photo' | 'illustration' | 'product' | 'portrait' | 'landscape' | 'nightSky' | 'drama' | 'interior' | 'render3d' | 'fantasy' | 'sciFi' | 'bookCover' | 'albumArt' | 'abstract' | 'fashion' | 'map' | 'tech' | 'concept';

const STUDIO_EXAMPLES: Readonly<Record<StudioExampleId, { icon: IconName; title(): string; text(): string }>> = {
    photo: { icon: 'camera', title: () => i18n.t('studio.examples.photo.title'), text: () => i18n.t('studio.examples.photo.text') },
    illustration: { icon: 'brush', title: () => i18n.t('studio.examples.illustration.title'), text: () => i18n.t('studio.examples.illustration.text') },
    product: { icon: 'archive', title: () => i18n.t('studio.examples.product.title'), text: () => i18n.t('studio.examples.product.text') },
    portrait: { icon: 'user', title: () => i18n.t('studio.examples.portrait.title'), text: () => i18n.t('studio.examples.portrait.text') },
    landscape: { icon: 'weather-sun', title: () => i18n.t('studio.examples.landscape.title'), text: () => i18n.t('studio.examples.landscape.text') },
    nightSky: { icon: 'weather-moon', title: () => i18n.t('studio.examples.nightSky.title'), text: () => i18n.t('studio.examples.nightSky.text') },
    drama: { icon: 'weather-thunder', title: () => i18n.t('studio.examples.drama.title'), text: () => i18n.t('studio.examples.drama.text') },
    interior: { icon: 'home', title: () => i18n.t('studio.examples.interior.title'), text: () => i18n.t('studio.examples.interior.text') },
    render3d: { icon: 'file-3d', title: () => i18n.t('studio.examples.render3d.title'), text: () => i18n.t('studio.examples.render3d.text') },
    fantasy: { icon: 'sword', title: () => i18n.t('studio.examples.fantasy.title'), text: () => i18n.t('studio.examples.fantasy.text') },
    sciFi: { icon: 'star', title: () => i18n.t('studio.examples.sciFi.title'), text: () => i18n.t('studio.examples.sciFi.text') },
    bookCover: { icon: 'book-open', title: () => i18n.t('studio.examples.bookCover.title'), text: () => i18n.t('studio.examples.bookCover.text') },
    albumArt: { icon: 'file-audio', title: () => i18n.t('studio.examples.albumArt.title'), text: () => i18n.t('studio.examples.albumArt.text') },
    abstract: { icon: 'shape-ellipse', title: () => i18n.t('studio.examples.abstract.title'), text: () => i18n.t('studio.examples.abstract.text') },
    fashion: { icon: 'glasses', title: () => i18n.t('studio.examples.fashion.title'), text: () => i18n.t('studio.examples.fashion.text') },
    map: { icon: 'file-map', title: () => i18n.t('studio.examples.map.title'), text: () => i18n.t('studio.examples.map.text') },
    tech: { icon: 'hardware', title: () => i18n.t('studio.examples.tech.title'), text: () => i18n.t('studio.examples.tech.text') },
    concept: { icon: 'thinking', title: () => i18n.t('studio.examples.concept.title'), text: () => i18n.t('studio.examples.concept.text') }
};

const isStudioExampleId = (value: string): value is StudioExampleId => Object.hasOwn(STUDIO_EXAMPLES, value);

const shuffle = (items: readonly StudioExampleId[]): readonly StudioExampleId[] => {
    const result = [...items];
    for (let index = result.length - 1; index > 0; index -= 1) {
        const other = Math.floor(Math.random() * (index + 1));
        const current = result[index];
        const swap = result[other];
        if (current === undefined || swap === undefined) continue;
        result[index] = swap;
        result[other] = current;
    }
    return result;
};

const STUDIO_EXAMPLE_IDS = shuffle(Object.keys(STUDIO_EXAMPLES).filter(isStudioExampleId));

const EDIT_EXAMPLES = [
    { id: 'storm', icon: 'weather-thunder', title: () => i18n.t('studio.editExamples.storm.title'), text: () => i18n.t('studio.editExamples.storm.text') },
    { id: 'light', icon: 'weather-sun', title: () => i18n.t('studio.editExamples.light.title'), text: () => i18n.t('studio.editExamples.light.text') },
    { id: 'remove', icon: 'eraser', title: () => i18n.t('studio.editExamples.remove.title'), text: () => i18n.t('studio.editExamples.remove.text') },
    { id: 'background', icon: 'file-image', title: () => i18n.t('studio.editExamples.background.title'), text: () => i18n.t('studio.editExamples.background.text') },
    { id: 'monochrome', icon: 'monochrome', title: () => i18n.t('studio.editExamples.monochrome.title'), text: () => i18n.t('studio.editExamples.monochrome.text') },
    { id: 'restore', icon: 'sparkle', title: () => i18n.t('studio.editExamples.restore.title'), text: () => i18n.t('studio.editExamples.restore.text') },
    { id: 'watercolor', icon: 'brush', title: () => i18n.t('studio.editExamples.watercolor.title'), text: () => i18n.t('studio.editExamples.watercolor.text') },
    { id: 'blur', icon: 'user', title: () => i18n.t('studio.editExamples.blur.title'), text: () => i18n.t('studio.editExamples.blur.text') },
    { id: 'recolor', icon: 'highlighter', title: () => i18n.t('studio.editExamples.recolor.title'), text: () => i18n.t('studio.editExamples.recolor.text') },
    { id: 'straighten', icon: 'horizon', title: () => i18n.t('studio.editExamples.straighten.title'), text: () => i18n.t('studio.editExamples.straighten.text') }
] satisfies readonly { id: string; icon: IconName; title(): string; text(): string }[];

const exampleText = (mode: StudioMode, id: string): string | null => {
    if (mode === 'edit') return EDIT_EXAMPLES.find((example) => example.id === id)?.text() ?? null;
    return mode === 'create' && isStudioExampleId(id) ? STUDIO_EXAMPLES[id].text() : null;
};

const setupReason = (state: StudioSessionState): StudioSetupReason | null => {
    if (state.catalogStatus === 'error') return 'error';
    return state.catalogStatus === 'ready' && modelsFor(state, operationFor(state.mode)).length === 0 ? state.mode : null;
};

const placeholderKey = (state: StudioSessionState): string => {
    if (state.stage.some((batch) => !isResultGroupSuppressed(state, stageBatchJobs(state, batch))) || standaloneResults(state).length > 0) return 'none';
    return state.mode === 'create' ? 'empty' : state.mode;
};

const reasonTitle = (reason: StudioSetupReason): string => (reason === 'error' ? i18n.t('studio.setup.errorTitle') : i18n.t('studio.setup.operationUnavailable', { operation: operationTitle(operationFor(reason)) }));

const reasonText = (reason: StudioSetupReason, canSetUp: boolean): string => {
    if (reason === 'error') return i18n.t('studio.setup.errorText');
    return canSetUp ? i18n.t('studio.setup.modelText') : i18n.t('studio.setup.askAdmin');
};

const setupAction = (reason: StudioSetupReason, canSetUp: boolean, inPlugins: boolean): TrustedHtml => {
    if (reason === 'error') return button(i18n.t('studio.setup.retry'), { variant: 'neutral', action: STUDIO_ACTIONS.reloadCatalog });
    if (!canSetUp) return EMPTY_UI_HTML;
    if (inPlugins) return uiHtml`<a class="ui-button ui-variant-neutral" href="#plugins">${iconSlot('plugin')}<span>${i18n.t('nav.plugins')}</span></a>`;
    return uiHtml`<a class="ui-button ui-variant-neutral" href="#models">${iconSlot('model-default')}<span>${i18n.t('nav.models')}</span></a>`;
};

const renderSetupNotice = (state: StudioSessionState): { key: string; markup: TrustedHtml } | null => {
    const reason = setupReason(state);
    if (reason === null) return null;
    const canSetUp = state.access.configureModels;
    const operation = operationFor(state.mode);
    const unavailable = reason === 'error' || !canSetUp ? [] : unavailableModelsFor(state, operation);
    const inPlugins = state.access.manage && unavailable.some((model) => model.operations[operation]?.some((exclusion) => PLUGIN_REASONS.has(exclusion.reason)));
    const action = setupAction(reason, canSetUp, inPlugins);
    const text = unavailable.length > 0 ? unavailable.map((model) => unavailableModelText(model, operation)).join('; ') : reasonText(reason, canSetUp);
    const tone = reason === 'error' ? 'error' : 'info';
    const key = `setup:${reason}:${unavailable.length > 0 ? `${String(inPlugins)}:${text}` : String(canSetUp)}`;
    const markup = uiHtml`<div class="form-disclaimer form-disclaimer-${tone} studio-inline-notice studio-setup-notice" data-presence data-presence-atomic data-presence-key="${uiAttr(key)}" role="${reason === 'error' ? 'alert' : 'status'}" tabindex="-1">
        <div class="studio-setup-notice-copy"><strong>${reasonTitle(reason)}.</strong> ${text}</div>
        ${action.html === '' ? EMPTY_UI_HTML : uiHtml`<div class="studio-setup-notice-actions">${action}</div>`}
    </div>`;
    return { key, markup };
};

const emptySubtitle = (mode: StudioMode): string => (mode === 'upscale' ? i18n.t('studio.empty.upscaleSubtitle') : mode === 'edit' ? i18n.t('studio.empty.editSubtitle') : i18n.t('studio.empty.subtitle'));

const renderEmpty = (mode: StudioMode): TrustedHtml => {
    const subtitles = STUDIO_MODES.map((option) => uiHtml`<span class="studio-empty-subtitle-text${option === mode ? ' studio-empty-subtitle' : ''}" ${uiAttributes({ 'data-studio-empty-mode': option, inert: option !== mode })}>${emptySubtitle(option)}</span>`);
    const createExamples = STUDIO_EXAMPLE_IDS.map((id) => ({ id, ...STUDIO_EXAMPLES[id] }));
    const carousels = STUDIO_MODES.filter((option) => option !== 'upscale').map((option) => {
        const examples = option === 'create' ? createExamples : EDIT_EXAMPLES;
        const cards = examples.map((example) => ({ id: example.id, title: example.title(), text: example.text(), icon: icon(example.icon, 24) }));
        return uiHtml`<div class="studio-examples-set" ${uiAttributes({ 'data-studio-example-mode': option, inert: option !== (mode === 'upscale' ? 'create' : mode) })}>
            ${renderSuggestionCards({ action: STUDIO_ACTIONS.example, listLabel: i18n.t('studio.empty.examples'), cards })}
        </div>`;
    });
    return uiHtml`<div class="studio-placeholder studio-placeholder--empty" data-presence data-presence-atomic>
        <div class="studio-empty-header">
            <div class="studio-empty-title-row"><span class="studio-empty-icon" aria-hidden="true">${icon('studio', 40)}</span><h3 class="studio-empty-heading">${i18n.t('studio.empty.title')}</h3></div>
            <p class="studio-empty-subtitles">${joinUiHtml(subtitles)}</p>
        </div>
        <div class="studio-examples" ${uiAttributes({ inert: mode === 'upscale' })}>
            <div class="studio-examples-track"><div class="studio-examples-content">${joinUiHtml(carousels)}</div></div>
        </div>
    </div>`;
};

const renderPlaceholderMarkup = (state: StudioSessionState): TrustedHtml | null => {
    const key = placeholderKey(state);
    return key === 'none' ? null : renderEmpty(state.mode);
};

export { exampleText, placeholderKey, renderPlaceholderMarkup, renderSetupNotice };
