/* SoAI - Shared models bars [frontend/assets/ts/core/models/requestdistributionglass/bars.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import type { RequestDistributionEntry } from '@core/models/requestDistribution.ts';
import { resolveRequestDistributionColor, toSurfaceColor } from '@core/models/requestDistributionColors.ts';
import { bodyTint, clipPathDef, clipUrl, cylinderSidePath, cylinderWall, darkenFace, depthTint, frontArcPath, glassFaceMarkup, groundShadowMarkup, LIGHT_POINT, lightenFace, nextGlassClipId, rimPath } from '@core/models/requestdistributionglass/glassMaterial.ts';
import type { RequestDistributionGlassInput, RequestDistributionGlassParts } from '@core/models/requestdistributionglass/glassParts.ts';
import type { TrustedHtml } from '@core/security/public.ts';
import { EMPTY_UI_HTML, joinUiHtml, uiHtml } from '@core/security/uiHtml.ts';
import { formatVectorNumber } from '@core/ui/icons/requestDistributionVectorMarkup.ts';

interface BarGeometry {
    barGap: number;
    radiusX: number;
    radiusY: number;
    slotWidth: number;
    baselineY: number;
    plotLeft: number;
    plotHeight: number;
}

interface BarColumn {
    centerX: number;
    topY: number;
}

interface BarFaceParts {
    defs: TrustedHtml[];
    bodies: TrustedHtml[];
    rims: TrustedHtml[];
}

const BARS_PADDING_TOP = 14;
const BARS_PADDING_BOTTOM = 18;
const BARS_PADDING_SIDE = 16;
const BARS_GAP_RATIO = 0.32;
const BARS_TILT_RATIO = 0.42;
const BARS_MIN_WIDTH = 4;
const BARS_MIN_HEIGHT = 2;
const BARS_LIP_RATIO = 0.11;
const BARS_MIN_LIP = 1.4;

const computeBarGeometry = (width: number, height: number, count: number): BarGeometry | null => {
    const usableWidth = width - BARS_PADDING_SIDE * 2;
    const usableHeight = height - BARS_PADDING_TOP - BARS_PADDING_BOTTOM;
    if (usableWidth <= 0 || usableHeight <= 0 || count <= 0) {
        return null;
    }
    const slotWidth = usableWidth / count;
    const barWidth = Math.max(BARS_MIN_WIDTH, slotWidth * (1 - BARS_GAP_RATIO));
    const radiusX = barWidth / 2;
    const radiusY = radiusX * BARS_TILT_RATIO;
    const plotHeight = usableHeight - radiusY * 2;
    if (plotHeight <= 0) {
        return null;
    }
    return { barGap: slotWidth - barWidth, radiusX, radiusY, slotWidth, baselineY: height - BARS_PADDING_BOTTOM, plotLeft: BARS_PADDING_SIDE, plotHeight };
};

const resolveBarColumn = (geometry: BarGeometry, index: number, ratio: number): BarColumn => ({
    centerX: geometry.plotLeft + geometry.barGap / 2 + index * geometry.slotWidth + geometry.radiusX,
    topY: geometry.baselineY - Math.max(BARS_MIN_HEIGHT, geometry.plotHeight * ratio)
});

const backArcPath = (centerX: number, centerY: number, radiusX: number, radiusY: number): string => `M ${formatVectorNumber(centerX - radiusX)} ${formatVectorNumber(centerY)} A ${formatVectorNumber(radiusX)} ${formatVectorNumber(radiusY)} 0 0 1 ${formatVectorNumber(centerX + radiusX)} ${formatVectorNumber(centerY)}`;

const ellipseClip = (prefix: string, centerX: number, centerY: number, radiusX: number, radiusY: number, parts: BarFaceParts): string => {
    const id = nextGlassClipId(prefix);
    parts.defs.push(clipPathDef(id, uiHtml`<ellipse cx="${formatVectorNumber(centerX)}" cy="${formatVectorNumber(centerY)}" rx="${formatVectorNumber(radiusX)}" ry="${formatVectorNumber(radiusY)}" />`));
    return clipUrl(id);
};

const flatTop = (geometry: BarGeometry, column: BarColumn, base: string, parts: BarFaceParts): void => {
    const { radiusX, radiusY } = geometry;
    const lip = Math.max(BARS_MIN_LIP, radiusX * BARS_LIP_RATIO);
    const lift = (lip * radiusY) / radiusX;
    const innerRadiusX = radiusX - lip;
    const innerRadiusY = radiusY - lift;
    const innerCenterY = column.topY - lift * 0.6;
    const rimBackground = `linear-gradient(180deg, ${depthTint(darkenFace(base, 0.7), 84)} ${formatVectorNumber(column.topY - radiusY)}px, ${bodyTint(base, 52)} ${formatVectorNumber(column.topY + radiusY * 0.2)}px, ${bodyTint(lightenFace(base, 0.5), 62)} ${formatVectorNumber(column.topY + radiusY)}px)`;
    parts.bodies.push(glassFaceMarkup({ background: rimBackground, clipPath: ellipseClip('barlip', column.centerX, column.topY, radiusX, radiusY, parts), className: null }));
    const faceLightX = column.centerX + innerRadiusX * LIGHT_POINT.x;
    const faceLightY = innerCenterY + innerRadiusY * LIGHT_POINT.y;
    const faceBackground = `radial-gradient(${formatVectorNumber(innerRadiusX * 1.5)}px ${formatVectorNumber(innerRadiusY * 1.7)}px at ${formatVectorNumber(faceLightX)}px ${formatVectorNumber(faceLightY)}px, ${bodyTint(lightenFace(base, 0.4), 60)} 0%, ${bodyTint(lightenFace(base, 0.28), 56)} 60%, ${bodyTint(lightenFace(base, 0.16), 54)} 100%)`;
    parts.bodies.push(glassFaceMarkup({ background: faceBackground, clipPath: ellipseClip('bartop', column.centerX, innerCenterY, innerRadiusX, innerRadiusY, parts), className: null }));
    parts.rims.push(rimPath(frontArcPath(column.centerX, column.topY, radiusX, radiusY), 'distribution-chart-3d__rim distribution-chart-3d__rim--lip'));
    parts.rims.push(rimPath(backArcPath(column.centerX, innerCenterY, innerRadiusX, innerRadiusY), 'distribution-chart-3d__rim distribution-chart-3d__rim--hairline'));
};

const buildBar = (geometry: BarGeometry, column: BarColumn, base: string, parts: BarFaceParts): void => {
    const wallId = nextGlassClipId('barwall');
    parts.defs.push(clipPathDef(wallId, uiHtml`<path d="${cylinderSidePath(column.centerX, geometry.radiusX, geometry.radiusY, column.topY, geometry.baselineY)}" />`));
    const wallBackground = cylinderWall(column.centerX - geometry.radiusX, column.centerX + geometry.radiusX, column.topY, geometry.baselineY + geometry.radiusY, base);
    parts.bodies.push(glassFaceMarkup({ background: wallBackground, clipPath: clipUrl(wallId), className: 'distribution-chart-3d__face--depth' }));
    flatTop(geometry, column, base, parts);
};

const buildBarGround = (geometry: BarGeometry, column: BarColumn): TrustedHtml => groundShadowMarkup({ centerX: column.centerX + geometry.radiusX * 0.15, centerY: geometry.baselineY + geometry.radiusY * 0.55, radiusX: geometry.radiusX * 1.15, radiusY: geometry.radiusY * 1.05 });

const buildBarsGlassParts = (input: RequestDistributionGlassInput): RequestDistributionGlassParts => {
    if (input.width <= 0 || input.height <= 0 || input.colors.length === 0 || input.dataset.entries.length === 0) {
        return { defs: EMPTY_UI_HTML, bodies: EMPTY_UI_HTML, rims: EMPTY_UI_HTML };
    }
    const entries: readonly RequestDistributionEntry[] = input.dataset.entries;
    const geometry = computeBarGeometry(input.width, input.height, entries.length);
    if (geometry === null) {
        return { defs: EMPTY_UI_HTML, bodies: EMPTY_UI_HTML, rims: EMPTY_UI_HTML };
    }
    const maxValue = entries.reduce((max, entry) => (entry.value > max ? entry.value : max), 0);
    const grounds: TrustedHtml[] = [];
    const parts: BarFaceParts = { defs: [], bodies: [], rims: [] };
    entries.forEach((entry, index) => {
        const color = resolveRequestDistributionColor(input.colors, entry.swatchIndex, entry.swatchColor);
        if (!color) {
            throw new Error('Request distribution chart color palette is missing an entry');
        }
        const column = resolveBarColumn(geometry, index, maxValue > 0 ? entry.value / maxValue : 0);
        grounds.push(buildBarGround(geometry, column));
        buildBar(geometry, column, toSurfaceColor(color), parts);
    });
    return { defs: joinUiHtml(parts.defs), bodies: joinUiHtml([...grounds, ...parts.bodies]), rims: joinUiHtml(parts.rims) };
};

export { buildBarsGlassParts };
