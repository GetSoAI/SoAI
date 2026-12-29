/* SoAI - Shared modals modalhost effects [frontend/assets/ts/core/modals/modalhost/effects.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { measureElementBorderBoxDimensions } from '@core/layout/elementGeometry.ts';
import { calculateModalTranslateBoundaries } from '@core/modals/modalhost/geometry.ts';
import type { Boundaries, ModalBoundsDependencies, ModalPositionDependencies } from '@core/modals/modalhost/types.ts';
import type { Position } from '@core/modals/types.ts';
import { clampNumber } from '@core/primitives/clampNumber.ts';

const MODAL_TRANSLATE_X_PROPERTY = '--motion-modal-translate-x';
const MODAL_TRANSLATE_Y_PROPERTY = '--motion-modal-translate-y';

const formatPositionValue = (value: number): string => `${value}px`;

const readPositionValue = (content: HTMLElement, property: string): number => {
    const raw = content.style.getPropertyValue(property).trim() || getComputedStyle(content).getPropertyValue(property).trim();
    if (!raw) {
        return 0;
    }
    const parsed = Number.parseFloat(raw);
    return Number.isFinite(parsed) ? parsed : 0;
};

const applyPosition = (content: Element | null, position: Position | null): void => {
    if (content instanceof HTMLElement && position) {
        content.style.setProperty(MODAL_TRANSLATE_X_PROPERTY, formatPositionValue(position.x));
        content.style.setProperty(MODAL_TRANSLATE_Y_PROPERTY, formatPositionValue(position.y));
    }
};

const readModalPosition = (content: Element): Position => {
    if (!(content instanceof HTMLElement)) throw new Error('Modal content must be an HTMLElement');
    return {
        x: readPositionValue(content, MODAL_TRANSLATE_X_PROPERTY),
        y: readPositionValue(content, MODAL_TRANSLATE_Y_PROPERTY)
    };
};

const calculateModalBoundaries = ({ content, sizeOverride = null }: ModalBoundsDependencies): Boundaries => {
    if (!(content instanceof HTMLElement)) throw new Error('Modal content must be an HTMLElement');
    const measuredSize = sizeOverride ?? measureElementBorderBoxDimensions(content);
    const width = Math.max(measuredSize.width, 1);
    const height = Math.max(measuredSize.height, 1);
    return calculateModalTranslateBoundaries({ content, width, height });
};

const clampPosition = ({ content, position, sizeOverride = null }: ModalPositionDependencies): Position => {
    const boundaries = calculateModalBoundaries({ content, sizeOverride });
    return {
        x: clampNumber(position.x, boundaries.minX, boundaries.maxX),
        y: clampNumber(position.y, boundaries.minY, boundaries.maxY)
    };
};

const enforceBoundaries = ({ content, sizeOverride = null }: ModalBoundsDependencies): Position => {
    const current = readModalPosition(content);
    const clamped = clampPosition({ content, position: current, sizeOverride });
    if (clamped.x !== current.x || clamped.y !== current.y) {
        applyPosition(content, clamped);
    }
    return clamped;
};

export { applyPosition, calculateModalBoundaries, clampPosition, enforceBoundaries, readModalPosition };
