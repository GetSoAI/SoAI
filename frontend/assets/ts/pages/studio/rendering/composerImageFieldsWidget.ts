/* SoAI - Studio composer image and upscale source fields [frontend/assets/ts/pages/studio/rendering/composerImageFieldsWidget.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { captureReorderMotion } from '@core/animations/reorderMotion.ts';
import { reconcileChildNodes, reconcileNode } from '@core/dom/childNodeReconciliation.ts';
import { dom } from '@core/dom/dom.ts';
import { renderFileDropArea } from '@core/ui/fileDropArea.ts';
import { i18n } from '@core/i18n/index.ts';
import { renderLabelAttributes, type TrustedHtml } from '@core/security/public.ts';
import { EMPTY_UI_HTML, joinUiHtml, uiAttr, uiAttributes, uiHtml } from '@core/security/uiHtml.ts';
import { optionalStudioChild } from '@pages/studio/dom.ts';
import { STUDIO_ACTIONS } from '@pages/studio/actions.ts';
import type { StudioPageHost } from '@pages/studio/contracts/hostDomain.ts';
import type { StudioImageSource, StudioSessionState } from '@pages/studio/contracts/sessionDomain.ts';
import { fitSource, formatDimensions, sameSize } from '@pages/studio/mappers/geometryDomain.ts';
import { patchStudioControls } from '@pages/studio/rendering/keyedControlsWidget.ts';
import { morphStudioElements } from '@pages/studio/rendering/composerElementsWidget.ts';
import { button, chipLabel, formGroup, iconSlot, outputActions, overlayChip, roundButton } from '@pages/studio/rendering/studioMarkupDomain.ts';
import { commitAfterStudioExit } from '@pages/studio/services/exitMotionDomain.ts';
import { isMaskMissing, selectedModel, selectedOperation, unmaskableSize, upscaleSpecOf } from '@pages/studio/state/selectorsDomain.ts';
import { unmaskableSizeError } from '@pages/studio/state/validationDomain.ts';

const PERCENT_DIGITS = 0;

const referenceLimit = (state: StudioSessionState): number => selectedOperation(state)?.references.maximum ?? (state.mode === 'edit' ? 1 : 0);

const sourceFrame = (source: StudioImageSource, overlay: TrustedHtml, actions: TrustedHtml, chip: TrustedHtml): TrustedHtml => uiHtml`<div class="studio-output-frame studio-reference-frame">
    <img class="studio-output-backdrop" src="${uiAttr(source.src)}" alt="" aria-hidden="true">
    <button type="button" class="studio-output-open studio-reference-preview" data-action="${STUDIO_ACTIONS.openReference}" ${renderLabelAttributes(i18n.t('studio.tile.open', { label: source.name }))}><img class="studio-output-image" src="${uiAttr(source.src)}" alt="" draggable="false"></button>
    ${overlay}
    <div class="studio-reference-upload" role="status" aria-live="polite" ${uiAttributes({ hidden: source.upload !== 'uploading' })}>
        <span class="loading-spinner" aria-hidden="true"></span>
        <span class="visually-hidden">${i18n.t('studio.references.uploading', { name: source.name })}</span>
    </div>
    ${outputActions(actions)}
    ${chip}
</div>`;

const uploadChip = (source: StudioImageSource): TrustedHtml | null => {
    if (source.upload === 'failed') return overlayChip(chipLabel(i18n.t('studio.references.failedChip')), 'error');
    if (source.upload === 'unconfirmed') return overlayChip(chipLabel(i18n.t('studio.status.uncertain')), 'orange', i18n.t('fileExplorer.errors.publicationUncertain'));
    return null;
};

const renderReferenceTile = (state: StudioSessionState, reference: StudioImageSource, index: number): TrustedHtml => {
    const mask = index === 0 ? state.draft.mask : null;
    const canRemoveMask = index === 0 && (mask !== null || state.draft.maskNeedsReplacement);
    const count = state.draft.references.length;
    const role = index === 0 ? i18n.t('studio.references.primaryRole') : i18n.t('studio.references.guideRole', { index });
    const chip = uploadChip(reference) ?? (mask === null ? EMPTY_UI_HTML : overlayChip(uiHtml`${iconSlot('brush', 14)}${chipLabel(i18n.t('studio.references.maskChip', { percent: i18n.formatNumber(mask.percent, { maximumFractionDigits: PERCENT_DIGITS }) }))}`, 'violet'));
    const actions = joinUiHtml([roundButton('delete', 'close', i18n.t('studio.references.remove'), STUDIO_ACTIONS.removeReference), reference.upload === 'failed' ? roundButton('neutral', 'refresh', i18n.t('studio.references.retryUpload'), STUDIO_ACTIONS.retryUpload, { menuOrder: 10 }) : EMPTY_UI_HTML, canRemoveMask ? roundButton('delete', 'eraser', i18n.t('studio.references.removeMask'), STUDIO_ACTIONS.removeMask, { menuOrder: 40 }) : EMPTY_UI_HTML, count > 1 && index > 0 ? roundButton('neutral', 'arrow-left', index === 1 ? i18n.t('studio.references.makePrimary') : i18n.t('studio.references.moveEarlier'), STUDIO_ACTIONS.moveReferenceEarlier, { menuOrder: 20 }) : EMPTY_UI_HTML, count > 1 && index < count - 1 ? roundButton('neutral', 'arrow-right', i18n.t('studio.references.moveLater'), STUDIO_ACTIONS.moveReferenceLater, { menuOrder: 30 }) : EMPTY_UI_HTML]);
    const maskOverlay = mask === null ? EMPTY_UI_HTML : uiHtml`<img class="studio-output-image studio-reference-mask" src="${uiAttr(mask.overlay)}" alt="" draggable="false">`;
    return uiHtml`<figure class="studio-reference" data-reference="${uiAttr(reference.id)}" data-role="${index === 0 ? 'primary' : 'reference'}" draggable="${count > 1 && reference.upload !== 'uploading' ? 'true' : 'false'}">
        ${sourceFrame(reference, maskOverlay, actions, chip)}
        <figcaption class="studio-reference-caption"><span class="studio-reference-role u-truncate">${role}</span><span class="studio-reference-meta" dir="ltr" data-tooltip="${uiAttr(reference.name)}">${formatDimensions(reference.width, reference.height)}</span></figcaption>
    </figure>`;
};

const referencesHelp = (state: StudioSessionState, limit: number): string => {
    const references = state.draft.references;
    const operation = state.mode === 'edit' ? selectedOperation(state) : null;
    const help: string[] = [];
    if (references.length > 1) help.push(i18n.t('studio.references.helpMultiple'));
    else if (references.length > 0 && operation !== null && operation.maskMode !== 'forbidden') help.push(i18n.t('studio.references.helpMask'));
    const model = selectedModel(state);
    if (operation !== null && model !== null && references.length >= limit && limit > 0) help.push(i18n.plural('studio.references.helpLimit', limit, { model: model.display.title }));
    if (operation?.references.preparationPolicy === 'fit' && references.some((reference) => reference.width * reference.height > operation.references.maximumPixels)) help.push(i18n.t('studio.references.helpFit'));
    return help.join(' · ');
};

const referencesError = (state: StudioSessionState, limit: number): string => {
    const references = state.draft.references;
    const operation = state.mode === 'edit' ? selectedOperation(state) : null;
    const model = selectedModel(state);
    if (state.mode === 'create' && references.length > 0) return i18n.t('studio.references.errorCreate');
    if (operation !== null && model !== null && references.length > limit) return i18n.plural('studio.references.errorLimit', limit, { model: model.display.title, remove: references.length - limit });
    if (isMaskMissing(state)) return i18n.t('studio.references.errorMaskMissing');
    if (operation?.maskMode === 'forbidden' && state.draft.mask !== null) return i18n.t('studio.references.errorMaskUnsupported');
    return unmaskableSizeError(state) ?? '';
};

const renderReferencesField = (state: StudioSessionState): TrustedHtml => {
    const references = state.draft.references;
    const operation = state.mode === 'edit' ? selectedOperation(state) : null;
    const limit = referenceLimit(state);
    const canPaint = state.mode === 'edit' && operation !== null && operation.maskMode !== 'forbidden' && references[0]?.upload === 'ready';
    const missingMask = isMaskMissing(state);
    const unsupportedMask = (operation?.maskMode === 'forbidden' && state.draft.mask !== null) || unmaskableSize(state) !== null;
    const resolution = missingMask || unsupportedMask ? button(missingMask ? i18n.t('studio.references.continueWithoutMask') : i18n.t('studio.references.removeMask'), { action: STUDIO_ACTIONS.removeMask }) : EMPTY_UI_HTML;
    const actions = joinUiHtml([references.length < limit && limit > 1 ? button(i18n.t('studio.references.add'), { variant: 'success', action: STUDIO_ACTIONS.addReference, icon: 'add', tooltip: i18n.t('studio.references.addTooltip') }) : EMPTY_UI_HTML, canPaint ? button(state.draft.mask === null ? i18n.t('studio.references.paintMask') : i18n.t('studio.references.editMask'), { action: STUDIO_ACTIONS.paintMask, icon: 'brush', attributes: uiHtml`${uiAttributes({ disabled: !state.access.submit, 'aria-description': !state.access.submit ? i18n.t('studio.blocking.notAllowed') : null })}` }) : EMPTY_UI_HTML, resolution]);
    const tiles = joinUiHtml(references.map((reference, index) => renderReferenceTile(state, reference, index)));
    const body = references.length ? uiHtml`<div class="studio-reference-grid">${tiles}</div><div class="studio-reference-actions" ${uiAttributes({ hidden: actions.html === '' })}>${actions}</div>` : renderFileDropArea({ action: STUDIO_ACTIONS.addReference, title: i18n.t('studio.references.dropTitle'), hint: i18n.t('studio.references.dropHint'), icons: ['file-image'], localizeInModal: false });
    return formGroup('references', { label: references.length > 1 ? i18n.t('studio.references.labelMultiple') : i18n.t('studio.references.label'), body, help: referencesHelp(state, limit), error: referencesError(state, limit), presenceControl: true });
};

const sourceHelp = (state: StudioSessionState): string => {
    const source = state.draft.upscale.source;
    const model = selectedModel(state);
    const reach = upscaleSpecOf(model)?.reach[0];
    if (source === null || model === null || reach === undefined) return '';
    const fitted = fitSource(source, reach);
    return fitted === null || sameSize(fitted, source) ? '' : i18n.t('studio.source.fitHelp', { size: formatDimensions(fitted.width, fitted.height), model: model.display.title });
};

const renderSourceField = (state: StudioSessionState): TrustedHtml => {
    const source = state.draft.upscale.source;
    if (source === null) return formGroup('source', { label: i18n.t('studio.source.label'), body: renderFileDropArea({ action: STUDIO_ACTIONS.addUpscaleSource, title: i18n.t('studio.source.dropTitle'), hint: i18n.t('studio.references.dropHint'), icons: ['file-image'], localizeInModal: false }) });
    const uploading = source.upload === 'uploading';
    const actions = joinUiHtml([roundButton('delete', 'close', i18n.t('studio.references.remove'), STUDIO_ACTIONS.removeSource), uploading ? EMPTY_UI_HTML : roundButton('edit', 'replace', i18n.t('studio.source.replace'), STUDIO_ACTIONS.addUpscaleSource, { menuOrder: 20 }), source.upload === 'failed' ? roundButton('neutral', 'refresh', i18n.t('studio.references.retryUpload'), STUDIO_ACTIONS.retryUpload, { menuOrder: 10 }) : EMPTY_UI_HTML]);
    const body = uiHtml`<div class="studio-reference-grid studio-source-grid"><figure class="studio-reference" data-source="${uiAttr(source.id)}" data-role="primary">
        ${sourceFrame(source, EMPTY_UI_HTML, actions, uploadChip(source) ?? EMPTY_UI_HTML)}
        <figcaption class="studio-reference-caption"><span class="studio-reference-role u-truncate" dir="auto">${source.name}</span><span class="studio-reference-meta" dir="ltr">${formatDimensions(source.width, source.height)}</span></figcaption>
    </figure></div>`;
    return formGroup('source', { label: i18n.t('studio.source.label'), body, help: sourceHelp(state) });
};

const REFERENCE_GRID = '.studio-reference-grid';
const REFERENCE_CLASSES = new Set(['is-dragging']);
const REFERENCE_ACTIONS = '.studio-output-actions';
const REFERENCE_BUTTONS = '.studio-reference-actions';
const PRESENCE_ATTRIBUTES = new Set(['data-presence-state', 'inert', 'style']);
const REFERENCE_MENU_PATCH_OPTIONS = {
    preservedClassNames: new Set(['page-actions--dropdown', 'page-actions__menu--open']),
    preservedAttributeNames: new Set(['aria-expanded', 'popover', 'style', 'inert', 'data-presence-atomic', 'data-presence-state', 'data-presence-visual-only'])
};
const IMAGE_FIELD_MOTION_SELECTOR = ':is([data-reference], [data-source], .studio-reference-actions:not([hidden]), .ui-file-drop-area)';
const imageFieldMotionKey = (element: HTMLElement): string => element.dataset['reference'] ?? element.dataset['source'] ?? (element.classList.contains('studio-reference-actions') ? 'actions' : 'drop-area');
const imageFieldElements = (field: HTMLElement): HTMLElement[] => dom.resolveAll(IMAGE_FIELD_MOTION_SELECTOR, field).filter((element): element is HTMLElement => element instanceof HTMLElement);

const patchReferenceChildren = (target: Element, source: Element): boolean | null => {
    if (source instanceof HTMLElement && source.hidden) return false;
    if (target.matches(REFERENCE_GRID) && source.matches(REFERENCE_GRID)) {
        return reconcileChildNodes(target, Array.from(source.childNodes), { childKeyAttribute: 'data-reference', preservedClassNames: REFERENCE_CLASSES, patchChildren: patchReferenceChildren });
    }
    if (target.matches(REFERENCE_ACTIONS) && source.matches(REFERENCE_ACTIONS)) {
        return reconcileChildNodes(target, Array.from(source.childNodes), REFERENCE_MENU_PATCH_OPTIONS);
    }
    if (target instanceof HTMLElement && target.matches(REFERENCE_BUTTONS) && source.matches(REFERENCE_BUTTONS)) {
        return patchStudioControls(target, source.children, (existing, next) => reconcileNode(existing, next, { preservedAttributeNames: PRESENCE_ATTRIBUTES }));
    }
    return null;
};
const REFERENCE_FIELD_PATCH_OPTIONS = {
    preservedClassNames: REFERENCE_CLASSES,
    preservedAttributeNames: PRESENCE_ATTRIBUTES,
    patchChildren: patchReferenceChildren
};

const patchStudioImageField = (host: StudioPageHost, field: HTMLElement, next: HTMLElement, animate: boolean): void => {
    const wanted = imageFieldElements(next).map(imageFieldMotionKey);
    const departing = imageFieldElements(field).filter((element) => !wanted.includes(imageFieldMotionKey(element)));
    const restoreFocus = departing.some((element) => element.contains(host.documentRef.activeElement));
    commitAfterStudioExit(host, field, animate ? departing : [], () => {
        const current = imageFieldElements(field).map(imageFieldMotionKey);
        const moved = current.length !== wanted.length || current.some((key, index) => key !== wanted[index]);
        const motion = animate && moved ? captureReorderMotion(field, imageFieldMotionKey, [], IMAGE_FIELD_MOTION_SELECTOR, true) : null;
        morphStudioElements([[field, () => reconcileChildNodes(field, Array.from(next.childNodes), REFERENCE_FIELD_PATCH_OPTIONS)]], animate);
        motion?.play();
        if (restoreFocus && host.documentRef.activeElement === host.documentRef.body) optionalStudioChild(field, 'button:not([hidden], [inert] *)', HTMLElement)?.focus({ preventScroll: true });
    });
};

export { patchStudioImageField, renderReferencesField, renderSourceField };
