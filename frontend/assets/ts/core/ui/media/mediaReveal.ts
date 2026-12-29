/* SoAI - Decoded image reveal motion [frontend/assets/ts/core/ui/media/mediaReveal.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

const MEDIA_REVEAL_CLASS = 'ui-media-reveal';
const revealMedia = async (image: HTMLImageElement, delayMs = 0): Promise<boolean> => {
    image.classList.add(MEDIA_REVEAL_CLASS);
    image.dataset['mediaLoadState'] = 'loading';
    if (delayMs > 0) image.style.setProperty('--media-reveal-delay', `${String(delayMs)}ms`);
    else image.style.removeProperty('--media-reveal-delay');
    const decoded = await image.decode().then(
        () => true,
        () => false
    );
    if (!image.isConnected) return false;
    image.dataset['mediaLoadState'] = decoded ? 'loaded' : 'error';
    return decoded;
};

export { revealMedia };
