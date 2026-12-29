/* SoAI - Shared throughput recorder size, presence and environment observers [frontend/assets/ts/core/ui/icons/throughputrecorder/runtime.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { REDUCED_MOTION_MEDIA_QUERY, isReducedAnimationScope } from '@core/animations/speed.ts';
import { getBody, getDevicePixelRatio, getDocumentElement, getMatchMedia, getMutationObserverCtor } from '@core/environment/public.ts';
import { observePresentedElement } from '@core/lifecycle/presentedElement.ts';
import type { RecorderParts } from '@core/ui/icons/throughputrecorder/types.ts';

interface RecorderRuntimeHandlers {
    onSize: (width: number, height: number) => void;
    onChange: () => void;
    signal: AbortSignal;
}

interface RecorderRuntime {
    animating: () => boolean;
    presented: () => boolean;
}

const ENVIRONMENT_ATTRIBUTES = ['class', 'data-theme', 'data-transition-level', 'data-animation-speed'];
const COLOR_SCHEME_MEDIA_QUERY = '(prefers-color-scheme: dark)';

const observeRecorderRuntime = ({ root, canvas }: RecorderParts, { onSize, onChange, signal }: RecorderRuntimeHandlers): RecorderRuntime => {
    const matchMedia = getMatchMedia();
    let width = 0;
    let height = 0;
    let presented = false;
    let ratioQuery: MediaQueryList | null = null;
    const measure = (): void => {
        const ratio = getDevicePixelRatio();
        onSize(Math.round(width * ratio), Math.round(height * ratio));
    };
    const watchRatio = (): void => {
        ratioQuery?.removeEventListener('change', onRatio);
        ratioQuery = matchMedia(`(resolution: ${getDevicePixelRatio()}dppx)`);
        ratioQuery.addEventListener('change', onRatio, { signal });
    };
    function onRatio(): void {
        watchRatio();
        measure();
    }
    const sizes = new ResizeObserver((entries) => {
        const entry = entries.at(-1);
        if (!entry) return;
        width = entry.contentRect.width;
        height = entry.contentRect.height;
        measure();
    });
    const presence = observePresentedElement(root, null, (next) => {
        presented = next;
        onChange();
    });
    const MutationObserverCtor = getMutationObserverCtor();
    const environment = new MutationObserverCtor(onChange);
    sizes.observe(canvas);
    environment.observe(getDocumentElement(), { attributes: true, attributeFilter: ENVIRONMENT_ATTRIBUTES });
    environment.observe(getBody(), { attributes: true, attributeFilter: ENVIRONMENT_ATTRIBUTES });
    watchRatio();
    for (const query of [REDUCED_MOTION_MEDIA_QUERY, COLOR_SCHEME_MEDIA_QUERY]) matchMedia(query).addEventListener('change', onChange, { signal });
    signal.addEventListener('abort', () => {
        sizes.disconnect();
        environment.disconnect();
        presence.dispose();
    });
    return {
        animating: () => presented && !isReducedAnimationScope(root),
        presented: () => presented
    };
};

export { observeRecorderRuntime };
