/* SoAI - Session-local Studio output placement [frontend/assets/ts/pages/studio/state/resultImagePlacementDomain.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import type { StudioJob, StudioSessionState, StudioStageBatch } from '@pages/studio/contracts/sessionDomain.ts';

type ResultImagePlacement = Map<string, Map<number, StudioStageBatch | null>>;

const sessions = new WeakMap<StudioSessionState, ResultImagePlacement>();
const noRemovedImages: ReadonlyMap<number, StudioStageBatch | null> = new Map();

const removedResultImages = (state: StudioSessionState, jobKey: string): ReadonlyMap<number, StudioStageBatch | null> => sessions.get(state)?.get(jobKey) ?? noRemovedImages;

const setResultImagePlacement = (state: StudioSessionState, jobKey: string, index: number, row: StudioStageBatch | null): void => {
    let placement = sessions.get(state);
    if (placement === undefined) {
        placement = new Map();
        sessions.set(state, placement);
    }
    let images = placement.get(jobKey);
    if (images === undefined) {
        images = new Map();
        placement.set(jobKey, images);
    }
    images.set(index, row);
};

const standaloneResults = (state: StudioSessionState, job?: StudioJob): StudioStageBatch[] => {
    const groups = job === undefined ? (sessions.get(state)?.values() ?? []) : [removedResultImages(state, job.key)];
    return Array.from(groups).flatMap((images) => Array.from(images.values()).filter((row): row is StudioStageBatch => row !== null));
};

const forgetResultImages = (state: StudioSessionState, jobKey: string): void => {
    sessions.get(state)?.delete(jobKey);
};

export { forgetResultImages, removedResultImages, setResultImagePlacement, standaloneResults };
