/* SoAI - Shared routing movable sections contracts [frontend/assets/ts/core/routing/pages/movablesections/types.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import type { GeometryPoint } from '@core/layout/elementGeometry.ts';
import type { CreateSectionOptions, GridPosition } from '@core/routing/pages/pagetypes/public.ts';
import type { MovableDropIndicator } from '@core/routing/pages/movablesections/dropIndicator.ts';
import type { PresentationOwner } from '@core/routing/router/types.ts';
import type { TrustedHtml } from '@core/security/public.ts';
import type { JsonObject, JsonValue } from '@core/types/jsonValues.ts';
import type { AutoScroller } from '@core/ui/AutoScroller.ts';
import type { GridAnimator } from '@core/ui/GridAnimator.ts';

type MovableSectionId = string;

interface MovableGridBreakpoint {
    maxWidth: number;
    columns: number;
}

interface MovableBreakpointResponsivePolicy {
    type: 'breakpoints';
    breakpoints: ReadonlyArray<MovableGridBreakpoint>;
}

interface MovableContentScaleResponsivePolicy {
    type: 'content-scale';
    referenceCellWidth: number;
    minimumContentScale: number;
}

type MovableResponsivePolicy = MovableBreakpointResponsivePolicy | MovableContentScaleResponsivePolicy;

interface MovableGridSettings {
    columns: number;
    baseCellHeight: number;
    dragThreshold: number;
    dragScale: number;
    responsive: MovableResponsivePolicy;
}

interface MovableSectionBlueprint {
    layout: GridPosition;
    showSubtitle: boolean;
    controls?: () => TrustedHtml;
}

interface MovableLongPressHandler {
    isAvailable: () => boolean;
    enter: () => boolean;
}

interface MovableSectionLayoutHost {
    optionalUI: (selector: string, context?: Element | null) => Element | null;
    optionalHTMLElement: (selector: string, context?: Element | null) => HTMLElement | null;
    requireHTMLElement: (selector: string, context?: Element | null) => HTMLElement;
    on: (target: EventTarget, event: string, handler: EventListener, options?: AddEventListenerOptions) => () => void;
    updateStyle: (element: Element | null, property: string, value: string) => void;
    updateStyles: (element: Element | null, styles: Record<string, string | null>) => void;
    applyGridPosition: (element: Element, position: GridPosition) => void;
    createSection: (id: string, options?: CreateSectionOptions) => HTMLElement;
    setTimer: (callback: () => void, delayMs: number) => number | null;
    clearTimer: (timerId: number | null) => void;
    logger: (level: 'debug', message: string, detail?: JsonValue | null | undefined) => void;
}

interface MovableSectionLayoutStoredState {
    layout: JsonValue | null | undefined;
    hiddenSectionIds: readonly string[];
}

interface MovableSectionLayoutStorageChange {
    layout?: JsonObject;
    hiddenSectionIds?: readonly string[];
}

interface MovableSectionLayoutStorage {
    read: () => MovableSectionLayoutStoredState;
    save: (change: MovableSectionLayoutStorageChange) => void;
}

interface MovableSectionLayoutConfig<TSectionId extends MovableSectionId> {
    logLabel: string;
    gridSelector: string;
    sectionSelector: string;
    sectionClassName: string;
    sectionIdAttribute: string;
    dragHandleSelector: string;
    invalidDragSelector: string;
    settings: MovableGridSettings;
    isSectionId: (value: string) => value is TSectionId;
    fixedSectionIds: ReadonlySet<TSectionId>;
    resolveTitle: (sectionId: TSectionId) => string;
    resolveSubtitle: (sectionId: TSectionId) => string;
}

interface MovableSectionLayoutDependencies<TSectionId extends MovableSectionId> {
    readonly owner: PresentationOwner;
    host: MovableSectionLayoutHost;
    storage: MovableSectionLayoutStorage;
    config: MovableSectionLayoutConfig<TSectionId>;
}

interface MovableGridMetrics {
    columns: number;
    paddingLeft: number;
    paddingRight: number;
    paddingTop: number;
    paddingBottom: number;
    columnGap: number;
    rowGap: number;
    cellWidth: number;
    cellHeight: number;
    contentScale: number;
}

interface MovableGridSpace {
    width: number;
    paddingLeft: number;
    paddingRight: number;
    paddingTop: number;
    paddingBottom: number;
    columnGap: number;
    rowGap: number;
}

interface MovableGridPresentation {
    collapsed: boolean;
    metrics: MovableGridMetrics;
}

interface MovableDragState<TSectionId extends MovableSectionId> {
    id: TSectionId;
    pointerId: number;
    section: HTMLElement;
    handle: HTMLElement;
    origin: GridPosition;
    source: Map<TSectionId, GridPosition>;
    list: MovableListSnapshot<TSectionId> | null;
    startX: number;
    startY: number;
    pointer: GeometryPoint;
    restOffset: GeometryPoint;
    dragStarted: boolean;
    grabOffsetX: number;
    grabOffsetY: number;
    gridOrigin: GeometryPoint;
    span: { width: number; height: number };
    preview: { x: number; y: number; metrics: MovableGridMetrics; layout: Map<TSectionId, GridPosition> } | null;
    indicator: MovableDropIndicator | null;
    cancelFrame: (() => void) | null;
    disposers: Array<() => void>;
}

interface MovableListSlot<TSectionId extends MovableSectionId> {
    id: TSectionId;
    section: HTMLElement;
    top: number;
    height: number;
}

interface MovableListSnapshot<TSectionId extends MovableSectionId> {
    slots: ReadonlyArray<MovableListSlot<TSectionId>>;
    gap: number;
    from: number;
    target: number;
}

interface MovableEditMotion {
    pause: (section: HTMLElement) => void;
    resume: (section: HTMLElement) => void;
}

interface MovableSectionLayoutContext<TSectionId extends MovableSectionId> {
    host: MovableSectionLayoutHost;
    config: MovableSectionLayoutConfig<TSectionId>;
    dragState: MovableDragState<TSectionId> | null;
    sectionDisposers: Array<() => void>;
    gridAnimator: GridAnimator | null;
    autoScroller: AutoScroller | null;
    metrics: MovableGridMetrics | null;
    gridElement: HTMLElement | null;
    currentColumns: number;
    collapsed: boolean;
    locked: boolean;
    suppressNextClick: boolean;
    longPressHandler: MovableLongPressHandler | null;
    longPressCancel: (() => void) | null;
    readonly editMotion: MovableEditMotion;
    refreshMetrics: () => void;
    getDisplayLayout: () => Map<TSectionId, GridPosition>;
    applyLayout: (layout: Map<TSectionId, GridPosition>) => void;
    commitDisplayLayout: (layout: Map<TSectionId, GridPosition>) => void;
    getActiveColumns: () => number;
}

export type { MovableDragState, MovableEditMotion, MovableListSlot, MovableLongPressHandler, MovableListSnapshot, MovableSectionLayoutStorageChange, MovableGridMetrics, MovableGridPresentation, MovableGridSettings, MovableGridSpace, MovableSectionBlueprint, MovableSectionId, MovableSectionLayoutConfig, MovableSectionLayoutContext, MovableSectionLayoutDependencies, MovableSectionLayoutHost, MovableSectionLayoutStorage };
