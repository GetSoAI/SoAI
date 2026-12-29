/* SoAI - Shared drawing tools and colors [frontend/assets/ts/core/drawing/drawingCatalog.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import type { DrawingDrawOperation, DrawingLimits, DrawingPoint, DrawingShapeOperation, DrawingStrokeOperation } from '@core/drawing/drawingRecords.ts';
import type { IconName } from '@core/ui/icons/iconRegistry.generated.ts';
import { DEFAULT_UI_FONT, type UiFontId } from '@core/ui/fontCatalog.ts';

const DRAWING_FONTS: readonly UiFontId[] = Object.freeze([DEFAULT_UI_FONT, 'atkinson-hyperlegible-next', 'barlow-condensed', 'archivo-black', 'fraunces', 'caveat', 'jetbrains-mono', 'cinzel']);

type DrawingFreehandToolType = 'pen' | 'brush' | 'highlighter' | 'eraser';
type DrawingShapeType = 'line' | 'rectangle' | 'ellipse';
type DrawingInkOperation = DrawingDrawOperation<DrawingFreehandToolType, DrawingShapeType>;
type DrawingStroke = DrawingStrokeOperation<DrawingFreehandToolType>;
type DrawingShape = DrawingShapeOperation<DrawingShapeType>;
type DrawingSurfacePoint = DrawingPoint;
type DrawingToolType = DrawingFreehandToolType | DrawingShapeType;
type DrawingColorId = 'black' | 'grey' | 'red' | 'orange' | 'yellow' | 'green' | 'teal' | 'blue' | 'purple' | 'brown';

type DrawingToolSection = 'draw' | 'erase' | 'shape';

type DrawingTool = Readonly<{
    type: DrawingToolType;
    section: DrawingToolSection;
    iconName: IconName;
    defaultSize: number;
    opacity: number;
}>;

type DrawingColor = Readonly<{
    id: DrawingColorId;
    value: string;
}>;

const DRAWING_LIMITS: DrawingLimits = Object.freeze({ retainedOperations: 2048, retainedPoints: 262144, gesturePoints: 32768 });

const DRAWING_SIZE_MIN = 1;
const DRAWING_SIZE_MAX = 48;
const DRAWING_DEFAULT_TOOL: DrawingToolType = 'pen';
const DRAWING_DEFAULT_COLOR = '#111111';
const DRAWING_HIGHLIGHTER_TIP = Object.freeze({ angle: -Math.PI / 6, aspectRatio: 0.4 });

const DRAWING_TOOLS: ReadonlyArray<DrawingTool> = Object.freeze([
    { type: 'pen', section: 'draw', iconName: 'pen', defaultSize: 2, opacity: 1 },
    { type: 'brush', section: 'draw', iconName: 'brush', defaultSize: 8, opacity: 1 },
    { type: 'highlighter', section: 'draw', iconName: 'highlighter', defaultSize: 16, opacity: 0.35 },
    { type: 'eraser', section: 'erase', iconName: 'eraser', defaultSize: 20, opacity: 1 },
    { type: 'line', section: 'shape', iconName: 'shape-line', defaultSize: 3, opacity: 1 },
    { type: 'rectangle', section: 'shape', iconName: 'shape-rectangle', defaultSize: 3, opacity: 1 },
    { type: 'ellipse', section: 'shape', iconName: 'shape-ellipse', defaultSize: 3, opacity: 1 }
]);

const DRAWING_COLORS: ReadonlyArray<DrawingColor> = Object.freeze([
    { id: 'black', value: DRAWING_DEFAULT_COLOR },
    { id: 'grey', value: '#7a7a7a' },
    { id: 'red', value: '#e03131' },
    { id: 'orange', value: '#f76707' },
    { id: 'yellow', value: '#fab005' },
    { id: 'green', value: '#2f9e44' },
    { id: 'teal', value: '#0c8599' },
    { id: 'blue', value: '#1c7ed6' },
    { id: 'purple', value: '#7048e8' },
    { id: 'brown', value: '#8d5a2b' }
]);

const findDrawingTool = (value: string | undefined): DrawingTool | null => DRAWING_TOOLS.find((tool) => tool.type === value) ?? null;

const requireDrawingTool = (type: DrawingToolType): DrawingTool => {
    const tool = findDrawingTool(type);
    if (tool === null) throw new Error(`Unknown drawing tool ${type}`);
    return tool;
};

const isDrawingShapeType = (type: DrawingToolType): type is DrawingShapeType => type === 'line' || type === 'rectangle' || type === 'ellipse';

const normalizeDrawingColor = (value: string | undefined): string | null => {
    const normalized = value?.trim().toLowerCase() ?? '';
    return /^#[0-9a-f]{6}$/.test(normalized) ? normalized : null;
};

export { DRAWING_LIMITS, DRAWING_COLORS, DRAWING_DEFAULT_COLOR, DRAWING_DEFAULT_TOOL, DRAWING_FONTS, DRAWING_HIGHLIGHTER_TIP, DRAWING_SIZE_MAX, DRAWING_SIZE_MIN, DRAWING_TOOLS, findDrawingTool, isDrawingShapeType, normalizeDrawingColor, requireDrawingTool };
export type { DrawingInkOperation, DrawingSurfacePoint, DrawingShape, DrawingStroke, DrawingColor, DrawingColorId, DrawingFreehandToolType, DrawingShapeType, DrawingTool, DrawingToolType };
