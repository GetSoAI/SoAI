/* SoAI - Shared UI grid animator [frontend/assets/ts/core/ui/GridAnimator.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { glideReorderTarget } from '@core/animations/reorderMotion.ts';
import { inlineDelta } from '@core/layout/direction.ts';

interface GridPosition {
    x: number;
    y: number;
    width: number;
    height: number;
}

interface PositionSnapshot {
    element: HTMLElement;
    gridX: number;
    gridY: number;
    gridWidth: number;
    gridHeight: number;
}

interface GridMetrics {
    cellWidth: number;
    cellHeight: number;
    columnGap: number;
    rowGap: number;
}

interface GridAnimatorOptions {
    gridElement: HTMLElement;
    getSections: (container: HTMLElement) => HTMLElement[];
    getSectionId: (section: HTMLElement) => string | null;
}

class GridAnimator {
    getSections: ((container: HTMLElement) => HTMLElement[]) | null;
    getSectionId: ((section: HTMLElement) => string | null) | null;
    gridElement: HTMLElement | null;
    positionSnapshot: Map<string, PositionSnapshot>;
    displacedElements: Set<HTMLElement>;

    constructor({ gridElement, getSections, getSectionId }: GridAnimatorOptions) {
        this.gridElement = gridElement;
        this.getSections = getSections;
        this.getSectionId = getSectionId;
        this.positionSnapshot = new Map();
        this.displacedElements = new Set();
    }

    capturePositions(excludeId: string | undefined, currentPositions: Map<string, GridPosition>): Map<string, PositionSnapshot> {
        const snapshot = new Map<string, PositionSnapshot>();
        const gridElement = this.gridElement;
        const getSections = this.getSections;
        const getSectionId = this.getSectionId;
        if (!gridElement || !getSections || !getSectionId) {
            this.positionSnapshot = snapshot;
            return snapshot;
        }
        const sections = getSections(gridElement);
        sections.forEach((section) => {
            const id = getSectionId(section);
            if (!id) {
                return;
            }
            if (id === excludeId) {
                return;
            }
            const position = currentPositions.get(id);
            if (!position) {
                return;
            }
            snapshot.set(id, {
                element: section,
                gridX: position.x,
                gridY: position.y,
                gridWidth: position.width,
                gridHeight: position.height
            });
        });
        this.positionSnapshot = snapshot;
        return snapshot;
    }

    animateToPreview(previewLayout: Map<string, GridPosition>, metrics: GridMetrics | null | undefined): void {
        if (!metrics) {
            return;
        }
        const cellWidth = metrics.cellWidth + metrics.columnGap;
        const cellHeight = metrics.cellHeight + metrics.rowGap;
        const snapshot = this.positionSnapshot;

        for (const [id, firstPosition] of snapshot.entries()) {
            const newGridPosition = previewLayout.get(id);
            if (!newGridPosition) {
                continue;
            }

            const gridDeltaX = newGridPosition.x - firstPosition.gridX;
            const gridDeltaY = newGridPosition.y - firstPosition.gridY;
            const deltaX = inlineDelta(gridDeltaX * cellWidth, firstPosition.element);
            const deltaY = gridDeltaY * cellHeight;

            if (Math.abs(deltaX) < 1 && Math.abs(deltaY) < 1) {
                this.clearElementDisplacement(firstPosition.element);
                continue;
            }

            this.displaceElement(firstPosition.element, deltaX, deltaY);
        }
    }

    displaceElement(element: HTMLElement, deltaX: number, deltaY: number): void {
        element.classList.add('is-displaced');
        glideReorderTarget(element, { x: deltaX, y: deltaY });
        this.displacedElements.add(element);
    }

    clearElementDisplacement(element: HTMLElement): void {
        if (!this.displacedElements.delete(element)) return;
        glideReorderTarget(element, { x: 0, y: 0 });
        element.classList.remove('is-displaced');
    }

    clearAllAnimations(): void {
        for (const element of new Set([...this.resolveSections(), ...this.displacedElements])) {
            glideReorderTarget(element, { x: 0, y: 0 }, undefined, false);
            element.classList.remove('is-displaced');
        }
        this.displacedElements.clear();
    }

    settleLayout(commit: () => void): ReadonlyMap<HTMLElement, Animation> {
        const slots = this.resolveSections().map((section) => ({ section, left: section.offsetLeft, top: section.offsetTop }));
        commit();
        const glides = new Map<HTMLElement, Animation>();
        for (const { section, left, top } of slots) {
            const glide = section.isConnected && !section.hidden ? glideReorderTarget(section, { x: 0, y: 0 }, { x: left - section.offsetLeft, y: top - section.offsetTop }) : null;
            if (glide !== null) glides.set(section, glide);
        }
        for (const element of this.displacedElements) element.classList.remove('is-displaced');
        this.displacedElements.clear();
        return glides;
    }

    resolveSections(): HTMLElement[] {
        return this.gridElement && this.getSections ? this.getSections(this.gridElement) : [];
    }

    clearSnapshot(): void {
        this.positionSnapshot.clear();
    }

    destroy(): void {
        this.clearAllAnimations();
        this.positionSnapshot.clear();
        this.gridElement = null;
        this.getSections = null;
        this.getSectionId = null;
    }
}

export { GridAnimator };
