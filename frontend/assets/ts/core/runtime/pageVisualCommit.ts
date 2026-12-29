/* SoAI - Shared runtime page visual commit [frontend/assets/ts/core/runtime/pageVisualCommit.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { measureElementBorderBoxDimensions } from '@core/layout/elementGeometry.ts';
import { isAbortError } from '@core/errors/abort.ts';
import { signalAborted } from '@core/lifecycle/abortSignals.ts';
import { requirePageTransitionSurface } from '@core/pageTransitions.ts';
import { awaitPresentationFrame } from '@core/runtime/animationFrames.ts';

interface PageVisualCommitHost {
    pageId: string;
    section: Element | null;
    flushDOMUpdates: () => void;
    contentSized?: boolean;
}

interface SurfaceLayoutSnapshot {
    width: number;
    height: number;
    top: number;
    left: number;
    childCount: number;
    offsetParent: Element | null;
}

const STABLE_FRAME_COUNT = 8;

const readSurfaceLayout = (surface: Element): SurfaceLayoutSnapshot => {
    if (!(surface instanceof HTMLElement)) throw new Error('Page transition surface must be an HTMLElement');
    const dimensions = measureElementBorderBoxDimensions(surface);
    return {
        width: dimensions.width,
        height: dimensions.height,
        top: surface.offsetTop,
        left: surface.offsetLeft,
        childCount: surface.childElementCount,
        offsetParent: surface.offsetParent
    };
};

const isSameSurfaceLayout = (previous: SurfaceLayoutSnapshot, next: SurfaceLayoutSnapshot): boolean => {
    return previous.width === next.width && previous.height === next.height && previous.top === next.top && previous.left === next.left && previous.childCount === next.childCount && previous.offsetParent === next.offsetParent;
};

const commitPageInitialVisualState = async (host: PageVisualCommitHost, signal: AbortSignal | null): Promise<void> => {
    host.flushDOMUpdates();
    if (signalAborted(signal)) return;
    try {
        const initialFrame = host.contentSized === false ? null : await awaitPresentationFrame(signal, 'Page visual commit aborted.');
        if (signalAborted(signal)) return;
        const section = host.section;
        if (!section) throw new Error(`${host.pageId}: transition section missing before reveal`);
        const { surface } = requirePageTransitionSurface(section);
        if (initialFrame !== 'frame') return;
        let stableFrames = 0;
        let previous = readSurfaceLayout(surface);
        while (stableFrames < STABLE_FRAME_COUNT) {
            const outcome = await awaitPresentationFrame(signal, 'Page visual commit aborted.');
            if (signalAborted(signal)) return;
            host.flushDOMUpdates();
            if (outcome === 'hidden') return;
            const next = readSurfaceLayout(surface);
            if (isSameSurfaceLayout(previous, next)) stableFrames += 1;
            else {
                stableFrames = 0;
                previous = next;
            }
        }
    } catch (error) {
        if (!isAbortError(error)) throw error;
    }
};

export { commitPageInitialVisualState };
