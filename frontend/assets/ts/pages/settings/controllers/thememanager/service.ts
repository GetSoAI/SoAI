/* SoAI - Settings page theme manager service [frontend/assets/ts/pages/settings/controllers/thememanager/service.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { INTERFACE_SCALE_CHANGED_EVENT } from '@core/layout/interfaceScale.ts';
import { LatestRequestController } from '@core/concurrency/latestRequest.ts';
import { optionalClosestElement } from '@core/dom/attributes.ts';
import { dom } from '@core/dom/dom.ts';
import { readFiniteInputValueOrNull, readTrimmedInputValue } from '@core/dom/formValues.ts';
import { narrowButton, narrowInput } from '@core/dom/narrowElement.ts';
import { getDocument, getWindow } from '@core/environment/public.ts';
import { ensureError } from '@core/errors/coerce.ts';
import { i18n } from '@core/i18n/index.ts';
import { normalizeProgressPercent } from '@core/primitives/progress.ts';
import { securityApi } from '@core/security/public.ts';
import { bindWallpaperVideoPlaybackPolicy, isWallpaperFile } from '@core/theme/wallpaperMedia.ts';
import { bindFileInputDrop } from '@core/ui/fileDropArea.ts';
import { setControlDisabledState } from '@core/ui/controls/disabledState.ts';
import { setLoadingButtonState } from '@core/ui/loadingbuttons/service.ts';
import { showOperationFailureNotification } from '@core/ui/notifications/operationFailure.ts';
import { setTooltipText } from '@core/ui/tooltips/tooltipAttributes.ts';
import { UI_IDS } from '@features/settings/public.ts';
import { commitDefaultWallpaper } from '@pages/settings/controllers/thememanager/backgroundSelection.ts';
import type { AddThemeManagerCleanup, RunDetachedWithBoundary, ThemeManagerHost } from '@pages/settings/controllers/thememanager/contracts.ts';
import { readBuiltInWallpaperOptionId, refreshWallpaperPreview, syncWallpaperPreviewHeight, updateWallpaperUI } from '@pages/settings/controllers/thememanager/effects.ts';
import { setupThemeOptionCarousel } from '@pages/settings/controllers/thememanager/themeOptionCarouselWidget.ts';
import { setupWallpaperThumbnailLoading } from '@pages/settings/controllers/thememanager/wallpaperThumbnailState.ts';
import { formatWallpaperOverlayValue } from '@pages/settings/controllers/thememanager/mappers.ts';
import { WallpaperPreviewController } from '@pages/settings/controllers/thememanager/wallpaperPreviewController.ts';
import { requireUiPrefsWallpaperOverlay } from '@pages/settings/controllers/uiprefs/guards.ts';

interface ThemeWallpaperControllerDependencies {
    host: ThemeManagerHost;
    addCleanup: AddThemeManagerCleanup;
    runDetachedWithBoundary: RunDetachedWithBoundary;
    isMounted: () => boolean;
    syncThemeProjections: () => void;
}

class ThemeWallpaperController {
    readonly #host: ThemeManagerHost;
    readonly #addCleanup: AddThemeManagerCleanup;
    readonly #runDetachedWithBoundary: RunDetachedWithBoundary;
    readonly #isMounted: () => boolean;
    readonly #syncThemeProjections: () => void;
    readonly #wallpaperRefresh = new LatestRequestController();
    #wallpaperDownloadInFlight = false;
    #backgroundSelectionInFlight = false;
    #transfersInFlight = 0;
    #previewController: WallpaperPreviewController | null = null;

    constructor({ host, addCleanup, runDetachedWithBoundary, isMounted, syncThemeProjections }: ThemeWallpaperControllerDependencies) {
        this.#syncThemeProjections = syncThemeProjections;
        this.#host = host;
        this.#addCleanup = addCleanup;
        this.#runDetachedWithBoundary = runDetachedWithBoundary;
        this.#isMounted = isMounted;
    }

    setupEventListeners(): void {
        const uploadButton = narrowButton(this.#host.pageDom.requireHTMLElement(UI_IDS.WALLPAPER_UPLOAD), 'Wallpaper upload button');
        const previewUploadButton = narrowButton(this.#host.pageDom.requireHTMLElement(UI_IDS.NO_WALLPAPER_MESSAGE), 'Wallpaper preview upload button');
        const fileInput = narrowInput(this.#host.pageDom.requireHTMLElement(UI_IDS.WALLPAPER_FILE), 'Wallpaper file input');
        const urlInput = narrowInput(this.#host.pageDom.requireHTMLElement(UI_IDS.WALLPAPER_URL), 'Wallpaper url input');
        const downloadButton = narrowButton(this.#host.pageDom.requireHTMLElement(UI_IDS.WALLPAPER_DOWNLOAD), 'Wallpaper download button');
        const overlaySlider = narrowInput(this.#host.pageDom.requireHTMLElement(UI_IDS.WALLPAPER_OVERLAY_SLIDER), 'Wallpaper overlay slider');

        if (fileInput.type !== 'file') {
            throw new TypeError('Wallpaper file input must be type="file"');
        }
        if (overlaySlider.type !== 'range') {
            throw new TypeError('Wallpaper overlay slider must be type="range"');
        }
        this.#syncDownloadButtonVisibility(urlInput, downloadButton);
        this.#previewController = new WallpaperPreviewController(
            {
                container: this.#host.pageDom.requireHTMLElement('.wallpaper-preview-container'),
                preview: this.#host.pageDom.requireHTMLElement(UI_IDS.WALLPAPER_PREVIEW),
                busy: this.#host.pageDom.requireHTMLElement(UI_IDS.WALLPAPER_PREVIEW_BUSY)
            },
            this.#host.pageResources
        );
        syncWallpaperPreviewHeight(this.#host);
        this.#setupBuiltInWallpaperOptions();
        this.#addCleanup(bindFileInputDrop(previewUploadButton, fileInput, this.#host.pageResources, () => this.#host.canManageWallpaper() && this.#host.getCurrentWallpaper() === null && !uploadButton.disabled && !this.#wallpaperDownloadInFlight && !this.#backgroundSelectionInFlight, isWallpaperFile));
        this.#addCleanup(bindWallpaperVideoPlaybackPolicy(() => this.#previewController?.syncPlayback()));
        this.#addCleanup(
            this.#host.pageResources.on(uploadButton, 'click', () => {
                if (this.#host.getCurrentWallpaper() !== null) {
                    this.#runDetachedWithBoundary('settings:theme:deleteWallpaper', async () => {
                        await this.#deleteWallpaper();
                    });
                    return;
                }
                fileInput.click();
            })
        );
        this.#addCleanup(
            this.#host.pageResources.on(previewUploadButton, 'click', () => {
                if (this.#host.getCurrentWallpaper() === null) fileInput.click();
            })
        );
        this.#addCleanup(this.#host.pageResources.on(getWindow(), 'resize', () => syncWallpaperPreviewHeight(this.#host)));
        this.#addCleanup(this.#host.pageResources.on(getWindow(), INTERFACE_SCALE_CHANGED_EVENT, () => syncWallpaperPreviewHeight(this.#host)));
        const fonts = getDocument().fonts;
        if (fonts) this.#addCleanup(this.#host.pageResources.on(fonts, 'loadingdone', () => syncWallpaperPreviewHeight(this.#host)));
        this.#addCleanup(
            this.#host.pageResources.on(fileInput, 'change', () => {
                const file = fileInput.files?.[0];
                if (!file) {
                    return;
                }
                this.#runDetachedWithBoundary('settings:theme:uploadWallpaper', async () => {
                    try {
                        await this.#uploadWallpaper(file);
                    } finally {
                        fileInput.value = '';
                    }
                });
            })
        );

        const downloadFromUrl = async (): Promise<void> => {
            if (this.#wallpaperDownloadInFlight) {
                return;
            }
            const url = this.#readDownloadWallpaperUrl(urlInput);
            if (url === null) {
                this.#syncDownloadButtonVisibility(urlInput, downloadButton);
                return;
            }
            await this.#downloadWallpaper(url);
        };

        this.#addCleanup(
            this.#host.pageResources.on(downloadButton, 'click', () => {
                this.#runDetachedWithBoundary('settings:theme:downloadWallpaper', async () => {
                    await downloadFromUrl();
                });
            })
        );
        this.#addCleanup(this.#host.pageResources.on(urlInput, 'input', () => this.#syncDownloadButtonVisibility(urlInput, downloadButton)));
        this.#addCleanup(
            this.#host.pageResources.on(urlInput, 'keypress', (event: Event) => {
                if (!(event instanceof KeyboardEvent)) {
                    return;
                }
                if (event.key === 'Enter') {
                    this.#runDetachedWithBoundary('settings:theme:downloadWallpaper', async () => {
                        await downloadFromUrl();
                    });
                }
            })
        );

        this.syncOverlay();

        this.#addCleanup(
            this.#host.pageResources.on(overlaySlider, 'input', () => {
                const safe = readFiniteInputValueOrNull(overlaySlider) ?? 0;
                const value = normalizeProgressPercent(safe) ?? 0;
                this.#host.uiPrefs.set('wallpaperOverlay', value);
                this.syncOverlay();
            })
        );
        this.syncView();
    }

    syncView(): void {
        if (this.#previewController !== null) updateWallpaperUI(this.#host, this.#previewController);
    }

    selectBackground(commit: () => void): void {
        this.#runDetachedWithBoundary('settings:theme:selectBackground', async () => {
            if (this.#backgroundSelectionInFlight || this.#transfersInFlight > 0) {
                return;
            }
            if (this.#host.getCurrentWallpaper() === null) {
                commit();
                this.#syncThemeProjections();
                return;
            }
            this.#backgroundSelectionInFlight = true;
            try {
                await this.#deleteWallpaper(commit);
            } finally {
                this.#backgroundSelectionInFlight = false;
            }
        });
    }

    syncOverlay(): void {
        const value = requireUiPrefsWallpaperOverlay(this.#host.uiPrefs.get('wallpaperOverlay'));
        const slider = narrowInput(this.#host.pageDom.requireHTMLElement(UI_IDS.WALLPAPER_OVERLAY_SLIDER), 'Wallpaper overlay slider');
        if (slider.value !== String(value)) slider.value = String(value);
        this.#host.pageDom.updateText(this.#host.pageDom.requireHTMLElement(UI_IDS.WALLPAPER_OVERLAY_VALUE), formatWallpaperOverlayValue(value));
        this.#host.applyWallpaperOverlay(String(value));
    }

    async reload(): Promise<void> {
        try {
            await this.#refreshWallpaperPreview();
        } catch (error) {
            this.#host.feedback.handle(ensureError(error), 'Theme wallpaper reload');
            this.#host.feedback.show(i18n.t('settings.notifications.wallpaperReloadFailed'), 'error');
        }
    }

    dispose(): void {
        this.#wallpaperRefresh.invalidate();
        this.#previewController?.dispose();
        this.#previewController = null;
    }

    #setupBuiltInWallpaperOptions(): void {
        const options = this.#host.pageDom.requireHTMLElement(UI_IDS.WALLPAPER_BUILTIN_OPTIONS);
        setupThemeOptionCarousel(options, this.#host, this.#addCleanup);
        setupWallpaperThumbnailLoading(options, '.wallpaper-builtin-option', this.#host.pageResources, this.#addCleanup);
        this.#addCleanup(
            this.#host.pageResources.on(options, 'click', (event: Event) => {
                const option = event.target instanceof Element ? optionalClosestElement(event.target, '.wallpaper-builtin-option', options) : null;
                if (option === null) {
                    return;
                }
                const id = readBuiltInWallpaperOptionId(option);
                if (this.#host.storage.getDefaultWallpaper() !== id) {
                    this.selectBackground(() => commitDefaultWallpaper(this.#host, id));
                }
            })
        );
    }

    #setWallpaperButtonLoading(isLoading: boolean): HTMLButtonElement {
        const button = narrowButton(this.#host.pageDom.requireHTMLElement(UI_IDS.WALLPAPER_UPLOAD), 'Wallpaper upload button');
        setLoadingButtonState(dom, button, isLoading);
        if (!isLoading) {
            setTooltipText(button, button.getAttribute('aria-label') ?? button.textContent?.trim() ?? '');
        }
        return button;
    }

    async #uploadWallpaper(file: File): Promise<void> {
        this.#setWallpaperButtonLoading(true);
        try {
            await this.#runWallpaperMutation(
                () => this.#host.uploadWallpaper(file),
                i18n.t('settings.notifications.wallpaperUploadSuccess'),
                'success',
                'Theme wallpaper upload',
                () => commitDefaultWallpaper(this.#host, null)
            );
        } finally {
            this.#setWallpaperButtonLoading(false);
        }
    }

    async #downloadWallpaper(url: string): Promise<void> {
        const downloadButton = narrowButton(this.#host.pageDom.requireHTMLElement(UI_IDS.WALLPAPER_DOWNLOAD), 'Wallpaper download button');
        const urlInput = narrowInput(this.#host.pageDom.requireHTMLElement(UI_IDS.WALLPAPER_URL), 'Wallpaper url input');
        this.#wallpaperDownloadInFlight = true;
        setControlDisabledState(downloadButton, true);
        try {
            await this.#runWallpaperMutation(
                () => this.#host.downloadWallpaper(url),
                i18n.t('settings.notifications.wallpaperDownloadSuccess'),
                'download',
                'Theme wallpaper download',
                () => {
                    urlInput.value = '';
                    commitDefaultWallpaper(this.#host, null);
                }
            );
        } finally {
            this.#wallpaperDownloadInFlight = false;
            this.#syncDownloadButtonVisibility(urlInput, downloadButton);
        }
    }

    async #deleteWallpaper(commit: () => void = () => undefined): Promise<void> {
        this.#setWallpaperButtonLoading(true);
        try {
            await this.#runWallpaperMutation(() => this.#host.deleteWallpaper(), i18n.t('settings.notifications.wallpaperDeleteSuccess'), 'success', 'Theme wallpaper delete', commit);
        } finally {
            this.#setWallpaperButtonLoading(false);
        }
    }

    async #runWallpaperMutation<T>(operation: () => Promise<T>, successMessage: string, notificationType: 'success' | 'download', context: string, commit: () => void): Promise<void> {
        const releaseBusy = this.#previewController?.holdBusy();
        this.#transfersInFlight += 1;
        try {
            if (!(await this.#attemptWallpaperOperation(operation, context))) {
                return;
            }
            this.#host.feedback.show(successMessage, notificationType);
            commit();
            await this.reload();
        } finally {
            this.#transfersInFlight -= 1;
            releaseBusy?.();
        }
    }

    async #attemptWallpaperOperation<T>(operation: () => Promise<T>, context: string): Promise<boolean> {
        try {
            await operation();
            return true;
        } catch (error) {
            this.#reportWallpaperOperationError(ensureError(error), context);
            return false;
        }
    }

    async #refreshWallpaperPreview(): Promise<void> {
        await this.#wallpaperRefresh.runLatest(async (run) => {
            await refreshWallpaperPreview({
                host: this.#host,
                syncView: this.#syncThemeProjections,
                isMounted: this.#isMounted,
                signal: run.signal,
                isCurrent: run.isCurrent
            });
        });
    }

    #reportWallpaperOperationError(error: Error, context: string): void {
        const runtimeError = ensureError(error);
        this.#host.feedback.handle(runtimeError, context);
        showOperationFailureNotification({
            error: runtimeError,
            fallbackMessage: String(runtimeError),
            rawMessage: true,
            showNotification: (message): void => this.#host.feedback.show(message, 'error')
        });
    }

    #readDownloadWallpaperUrl(input: HTMLInputElement): string | null {
        return securityApi.sanitizeAbsoluteHttpUrl(readTrimmedInputValue(input));
    }

    #syncDownloadButtonVisibility(input: HTMLInputElement, button: HTMLButtonElement): void {
        const isValidUrl = this.#readDownloadWallpaperUrl(input) !== null;
        button.hidden = !isValidUrl;
        setControlDisabledState(button, !isValidUrl || this.#wallpaperDownloadInFlight);
    }
}

export { ThemeWallpaperController };
