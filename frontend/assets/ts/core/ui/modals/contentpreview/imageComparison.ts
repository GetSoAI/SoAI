/* SoAI - Image comparison within the shared content preview [frontend/assets/ts/core/ui/modals/contentpreview/imageComparison.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { resolveApiErrorMessage } from '@core/api/errorPayloads.ts';
import { dom } from '@core/dom/dom.ts';
import { requireRootHTMLElement } from '@core/dom/typedElementResolver.ts';
import { isAbortError, runWithAbortSignalScope, throwIfAborted } from '@core/errors/abort.ts';
import { errorHandler } from '@core/errorHandler.ts';
import { i18n } from '@core/i18n/index.ts';
import { terminateHandledPromise } from '@core/primitives/terminateHandledPromise.ts';
import { ResourceTracker } from '@core/resourcetracker/service.ts';
import { handleSegmentedControlEvent } from '@core/ui/controls/segmentedcontrol/interaction.ts';
import { renderSegmentedControl, syncSegmentedControl } from '@core/ui/controls/segmentedcontrol/view.ts';
import { renderInlineLoadingStatus } from '@core/ui/loadingStatus.ts';
import { setTooltipText } from '@core/ui/tooltips/tooltipAttributes.ts';
import { createImageComparisonViewport } from '@core/ui/modals/contentpreview/imageComparisonViewport.ts';
import { loadContentPreviewImage } from '@core/ui/modals/contentpreview/imageViewerScene.ts';
import type { ContentPreviewMediaRequest } from '@core/ui/modals/contentpreview/types.ts';

const MODE_ACTION = 'content-preview-comparison-mode';
type ComparisonRequest = Pick<ContentPreviewMediaRequest, 'imageComparison' | 'sourceUrl'>;
type ComparisonPair = { modified: HTMLImageElement; url: string; targetIndex: number };

const mountImageComparison = (host: HTMLElement, initial: ComparisonRequest, setComparisonActive: (active: boolean) => void) => {
    const documentRef = host.ownerDocument;
    const resources = new ResourceTracker();
    let request = initial;
    let pending: AbortController | null = null;
    let requestAbort: (() => void) | null = null;
    let pair: ComparisonPair | null = null;
    const toolbar = documentRef.createElement('div');
    toolbar.className = 'content-preview-comparison-toolbar';
    const toggle = documentRef.createElement('button');
    toggle.type = 'button';
    toggle.className = 'ui-button ui-variant-neutral';
    toggle.textContent = i18n.t('contentPreview.comparison.open');
    const targetPicker = documentRef.createElement('select');
    targetPicker.className = 'form-input';
    targetPicker.setAttribute('aria-label', i18n.t('contentPreview.comparison.compareAgainst'));
    targetPicker.hidden = true;
    const status = documentRef.createElement('span');
    status.className = 'inline-loading-status content-preview-comparison-status';
    status.setAttribute('role', 'status');
    status.tabIndex = -1;
    const controls = documentRef.createElement('div');
    controls.hidden = true;
    const options = [
        { value: 'original', label: i18n.t('contentPreview.comparison.original') },
        { value: 'modified', label: i18n.t('contentPreview.comparison.modified') },
        { value: 'split', label: i18n.t('contentPreview.comparison.split') }
    ];
    dom.setHTML(controls, renderSegmentedControl({ name: MODE_ACTION, action: MODE_ACTION, role: 'radiogroup', label: i18n.t('contentPreview.comparison.open'), options, selectedValue: 'split' }));
    const segments = requireRootHTMLElement(controls, '.ui-segmented-control', 'Comparison modes');
    const originalOption = requireRootHTMLElement(segments, '[data-segmented-value="original"]', 'Comparison target option');
    const originalLabel = requireRootHTMLElement(originalOption, '.ui-segmented-control__label', 'Comparison target label');
    const stage = documentRef.createElement('div');
    stage.className = 'content-preview-comparison-stage';
    stage.hidden = true;
    const viewport = requireRootHTMLElement(host, '.content-preview-image-viewport', 'Image viewport');
    const info = requireRootHTMLElement(host, '.content-preview-image-info', 'Image details');
    const zoomValue = requireRootHTMLElement(info, '.content-preview-image-zoom-value', 'Image zoom');
    const actions = requireRootHTMLElement(info, '.content-preview-image-info-actions', 'Image controls');
    const comparisonViewport = createImageComparisonViewport(documentRef, zoomValue);
    stage.append(comparisonViewport.root, status);
    toolbar.append(toggle, targetPicker, controls);
    viewport.tabIndex = -1;
    viewport.after(stage);
    actions.prepend(toolbar);

    const setMode = (mode: string): void => {
        syncSegmentedControl(segments, mode);
        stage.dataset['mode'] = mode;
        comparisonViewport.setMode(mode);
    };
    const cancelPending = (): void => {
        const controller = pending;
        pending = null;
        controller?.abort();
    };
    const showStage = (visible: boolean): void => {
        if (visible) setComparisonActive(true);
        viewport.hidden = visible;
        stage.hidden = !visible;
        if (!visible) setComparisonActive(false);
    };
    const showStatus = (text = '', loading = false): void => {
        const container = loading ? stage : toolbar;
        if (text !== '' && status.parentElement !== container) container.append(status);
        renderInlineLoadingStatus(status, { text, loading });
    };
    const stop = (): void => {
        const restoreFocus = toolbar.contains(documentRef.activeElement) || stage.contains(documentRef.activeElement);
        cancelPending();
        comparisonViewport.reset();
        showStage(false);
        if (pair !== null) {
            URL.revokeObjectURL(pair.url);
            pair = null;
        }
        controls.hidden = true;
        targetPicker.hidden = true;
        toggle.hidden = request.imageComparison?.startActive === true;
        showStatus();
        setMode('split');
        if (restoreFocus && !toggle.hidden) toggle.focus({ preventScroll: true });
    };

    const start = async (): Promise<void> => {
        const { imageComparison: selected, sourceUrl } = request;
        if (!selected || selected.signal.aborted || toggle.disabled) return;
        const targetIndex = targetPicker.selectedIndex;
        const target = selected.targets[targetIndex] ?? selected.targets[0];
        cancelPending();
        if (pair?.targetIndex === targetIndex) {
            showStatus();
            return;
        }
        const controller = new AbortController();
        pending = controller;
        targetPicker.hidden = selected.targets.length < 2;
        controls.hidden = false;
        controls.inert = pair === null;
        showStage(true);
        showStatus(i18n.t('common.loading'), true);
        if (documentRef.activeElement === toggle) status.focus({ preventScroll: true });
        toggle.hidden = true;
        let pendingUrl: string | null = null;
        try {
            await runWithAbortSignalScope([selected.signal, controller.signal], async (signal) => {
                const loadOriginal = async () => {
                    const blob = await target.load(signal);
                    throwIfAborted(signal);
                    const url = URL.createObjectURL(blob);
                    pendingUrl = url;
                    return { url, image: await loadContentPreviewImage(url, target.label, documentRef, signal) };
                };
                const [{ url, image: originalImage }, modifiedImage] = await Promise.all([loadOriginal(), pair?.modified ?? loadContentPreviewImage(sourceUrl, i18n.t('contentPreview.comparison.modified'), documentRef, signal)]).catch((error: Error) => {
                    controller.abort();
                    throw error;
                });
                throwIfAborted(signal);
                originalImage.className = 'content-preview-comparison-original';
                modifiedImage.className = 'content-preview-comparison-modified';
                comparisonViewport.setPair(originalImage, modifiedImage);
                if (pair !== null) URL.revokeObjectURL(pair.url);
                pair = { modified: modifiedImage, url, targetIndex };
                pendingUrl = null;
                originalLabel.textContent = target.label;
                originalOption.setAttribute('aria-label', target.label);
                setTooltipText(originalOption, target.label);
                controls.inert = false;
                if (documentRef.activeElement === status) comparisonViewport.divider.focus({ preventScroll: true });
                showStatus();
            });
        } catch (error) {
            if (pending !== controller) return;
            if (pair === null) {
                const restoreFocus = documentRef.activeElement === status;
                showStage(false);
                controls.hidden = true;
                if (restoreFocus) viewport.focus({ preventScroll: true });
            } else targetPicker.selectedIndex = pair.targetIndex;
            if (isAbortError(error)) showStatus();
            else {
                errorHandler.warn('ContentPreviewComparison', 'Comparison image could not be loaded');
                showStatus(resolveApiErrorMessage(error) ?? i18n.t('contentPreview.comparison.loadFailed'));
            }
        } finally {
            if (pendingUrl !== null) URL.revokeObjectURL(pendingUrl);
            if (pending === controller) pending = null;
        }
    };

    const setRequest = (next: ComparisonRequest): void => {
        stop();
        requestAbort?.();
        request = next;
        const selected = next.imageComparison;
        toggle.disabled = false;
        toggle.hidden = selected?.startActive === true;
        toolbar.hidden = !selected || selected.signal.aborted;
        targetPicker.replaceChildren(
            ...(selected?.targets ?? []).map((target, index) => {
                const option = documentRef.createElement('option');
                option.value = String(index);
                option.textContent = target.label;
                return option;
            })
        );
        requestAbort = null;
        if (!selected || selected.signal.aborted) return;
        requestAbort = resources.addEventListener(
            selected.signal,
            'abort',
            () => {
                stop();
                toolbar.hidden = true;
            },
            { once: true }
        );
        if (selected.startActive === true) terminateHandledPromise(start());
    };

    resources.addEventListener(toggle, 'click', start);
    const handleMode = (event: Event): void => {
        handleSegmentedControlEvent(event, segments, MODE_ACTION, setMode);
    };
    resources.addEventListener(targetPicker, 'change', start);
    resources.addEventListener(segments, 'click', handleMode);
    resources.addEventListener(segments, 'keydown', handleMode);
    setRequest(initial);

    return {
        setRequest,
        beginNavigation: (): void => {
            stop();
            toggle.disabled = true;
        },
        cancelNavigation: (): void => {
            toggle.disabled = false;
        },
        dispose: (): void => {
            stop();
            comparisonViewport.dispose();
            terminateHandledPromise(resources.dispose());
        }
    };
};

export { MODE_ACTION, mountImageComparison };
